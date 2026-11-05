"""Optional live history acceptance with explicitly unchecked combined rules."""
import os
import uuid
from copy import deepcopy

import pytest

from docify.merge import build_merge_preview
from test_merge import merge_data
from test_v03_api import client,next_preview,preview_demo,save_demo
from test_v04_api import corrected_next_preview,import_payload


@pytest.mark.skipif(not os.getenv("DOCIFY_TEST_MONGODB_URI"),reason="No opt-in MongoDB test URI configured")
def test_live_validation_failure_is_saved_and_exportable(client,monkeypatch):
    from pymongo import MongoClient
    uri=os.environ["DOCIFY_TEST_MONGODB_URI"]
    monkeypatch.setenv("MONGODB_URI",uri)
    name="docify_test_"+uuid.uuid4().hex
    destination={"database":name,"collection":"students"}
    with MongoClient(uri,serverSelectionTimeoutMS=5000,tz_aware=True) as mongo:
        try:
            validator=deepcopy(build_merge_preview(*merge_data())["validator"])
            validator["$jsonSchema"]["properties"]["gpa"]["minimum"]=3.0
            # Combined validators are deliberately outside V0.5's native preflight
            # scope, so this tests the explicit fallback and V0.4 write reporting.
            mongo[name].create_collection("students",validator={"$and":[validator]},validationLevel="strict",validationAction="error")
            def approved(preview,review):
                payload=import_payload(preview,review)
                payload["confirm_unchecked_validation"]=True
                return payload
            sid,preview=preview_demo(client)
            def compare(sid,preview):
                response=client.post(f"/api/sessions/{sid}/compare",json={"preview_id":preview["preview_id"],"destination":destination})
                assert response.status_code==200,response.text
                return response.json()
            review=compare(sid,preview)
            assert review["destination_validation"]["status"]=="unavailable"
            result=client.post(f"/api/sessions/{sid}/import",json=approved(preview,review))
            assert result.status_code==200 and result.json()["inserted"]==2
            pipeline=save_demo(client)
            next_sid,next_batch=next_preview(client,pipeline)
            review=compare(next_sid,next_batch)
            response=client.post(f"/api/sessions/{next_sid}/import",json=approved(next_batch,review))
            assert response.status_code==200,response.text
            report=response.json()
            assert report["modified"]==1 and report["unchanged"]==1 and report["failed_total"]==1 and not report["complete"]
            assert report["failed"][0]["key"]=="00103" and report["failed"][0]["code"]==121
            assert any(issue["field"]=="gpa" and issue["rule"]=="minimum" for issue in report["failed"][0]["issues"])
            history=client.get(f"/api/imports/{report['run_id']}").json()
            assert history["status"]=="partial" and history["destination"]==destination
            exported=client.get(f"/api/imports/{report['run_id']}/failed").json()
            assert exported["records"][0]["document"]["student_id"]=="00103"
            assert mongo[name]["students"].count_documents({})==2
            client.delete(f"/api/sessions/{next_sid}")
            fixed_sid,fixed_batch=corrected_next_preview(client,pipeline)
            fixed_review=compare(fixed_sid,fixed_batch)
            assert fixed_review["summary"]["new"]==1 and fixed_review["summary"]["unchanged"]==2
            fixed=client.post(f"/api/sessions/{fixed_sid}/import",json=approved(fixed_batch,fixed_review))
            assert fixed.status_code==200 and fixed.json()["complete"] and fixed.json()["inserted"]==1
            assert mongo[name]["students"].count_documents({})==3
        finally:
            mongo.drop_database(name)
