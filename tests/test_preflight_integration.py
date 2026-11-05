"""Native MongoDB 6.0+ checks; only fresh random test databases are written."""
import os
import uuid
from copy import deepcopy

import pytest

from docify.comparison import compare_preview
from docify.engine import mongo_document
from docify.merge import build_merge_preview
from docify.mongo import import_comparison
from docify.preflight import attach_preflight
from test_merge import merge_data
from test_v03_api import client,next_preview,preview_demo,save_demo
from test_v04_api import corrected_next_preview,import_payload

pytestmark=pytest.mark.skipif(not os.getenv("DOCIFY_TEST_MONGODB_URI"),reason="No opt-in MongoDB test URI configured")


def test_live_native_preflight_blocks_before_writes_then_imports_corrected_batch(client,monkeypatch):
    from pymongo import MongoClient
    uri=os.environ["DOCIFY_TEST_MONGODB_URI"];monkeypatch.setenv("MONGODB_URI",uri)
    name="docify_test_"+uuid.uuid4().hex
    destination={"database":name,"collection":"students"}
    with MongoClient(uri,serverSelectionTimeoutMS=5000,tz_aware=True) as mongo:
        try:
            pipeline=save_demo(client);sid,baseline=preview_demo(client)
            def compare(sid,preview):
                response=client.post(f"/api/sessions/{sid}/compare",json={"preview_id":preview["preview_id"],"destination":destination})
                assert response.status_code==200,response.text
                return response.json()
            review=compare(sid,baseline)
            assert review["destination_validation"]["status"]=="passed",review
            assert "students" not in mongo[name].list_collection_names()
            response=client.post(f"/api/sessions/{sid}/import",json=import_payload(baseline,review))
            assert response.status_code==200 and response.json()["inserted"]==2
            validator=deepcopy(build_merge_preview(*merge_data())["validator"])
            validator["$jsonSchema"]["properties"]["gpa"]["minimum"]=3.0
            mongo[name].command({"collMod":"students","validator":validator})
            next_sid,next_batch=next_preview(client,pipeline)
            review=compare(next_sid,next_batch);check=review["destination_validation"]
            assert check["status"]=="blocked" and check["checked"]==2 and check["failed"]==1
            assert any(issue["field"]=="gpa" and issue["received_value"]==2.9 for issue in check["issues"][0]["issues"])
            blocked=client.post(f"/api/sessions/{next_sid}/import",json={**import_payload(next_batch,review),"confirm_unchecked_validation":True})
            assert blocked.status_code==409
            assert mongo[name]["students"].count_documents({})==2
            assert mongo[name]["students"].find_one({"student_id":"00102"})["gpa"]==3.2
            fixed_sid,fixed=corrected_next_preview(client,pipeline)
            review=compare(fixed_sid,fixed)
            assert review["destination_validation"]["status"]=="passed"
            changed=deepcopy(validator);changed["$jsonSchema"]["properties"]["gpa"]["minimum"]=3.5
            mongo[name].command({"collMod":"students","validator":changed})
            stale=client.post(f"/api/sessions/{fixed_sid}/import",json=import_payload(fixed,review))
            assert stale.status_code==409 and mongo[name]["students"].count_documents({})==2
            mongo[name].command({"collMod":"students","validator":validator})
            review=compare(fixed_sid,fixed)
            result=client.post(f"/api/sessions/{fixed_sid}/import",json=import_payload(fixed,review))
            assert result.status_code==200,result.text
            assert result.json()["inserted"]==1 and result.json()["modified"]==1 and result.json()["unchanged"]==1
            assert mongo[name]["students"].count_documents({})==3
        finally:mongo.drop_database(name)


def test_live_complete_images_literal_values_and_moderate_validation():
    from pymongo import MongoClient
    name="docify_test_"+uuid.uuid4().hex
    with MongoClient(os.environ["DOCIFY_TEST_MONGODB_URI"],serverSelectionTimeoutMS=5000,tz_aware=True) as mongo:
        try:
            collection=mongo[name]["students"]
            baseline=build_merge_preview(*merge_data())
            collection.insert_many([{**mongo_document(e),"external_requirement":"preserved"} for e in baseline["accepted"]])
            validator=deepcopy(baseline["validator"])
            validator["$jsonSchema"]["required"].append("external_requirement")
            validator["$jsonSchema"]["properties"]["external_requirement"]={"bsonType":"string"}
            mongo[name].command({"collMod":"students","validator":validator,"validationLevel":"strict"})
            datasets,plan=merge_data();datasets[0].records[0].values.update({"First Name":"$$NOW","GPA":"3.9"})
            preview=build_merge_preview(datasets,plan);review=compare_preview(preview,collection)
            attach_preflight(preview,collection,review)
            assert review["report"]["destination_validation"]["status"]=="passed"
            assert import_comparison(preview,collection,review)["modified"]==1
            stored=collection.find_one({"student_id":"00101"})
            assert stored["first_name"]=="$$NOW" and stored["external_requirement"]=="preserved"
            validator["$jsonSchema"]["properties"]["gpa"]["minimum"]=4.0
            mongo[name].command({"collMod":"students","validator":validator,"validationLevel":"moderate"})
            datasets[0].records[0].values["GPA"]="3.7"
            preview=build_merge_preview(datasets,plan);review=compare_preview(preview,collection);attach_preflight(preview,collection,review)
            check=review["report"]["destination_validation"]
            assert check["skipped_existing"]==1 and check["checked"]==0 and check["can_import"]
            assert import_comparison(preview,collection,review)["modified"]==1
        finally:mongo.drop_database(name)
