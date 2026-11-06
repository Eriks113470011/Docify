from copy import deepcopy
import json

import pytest
from pymongo.errors import OperationFailure

from docify import history
from docify.api import SESSIONS
from comparison_support import ReviewCollection
from test_preflight import collection_with_schema
from test_v03_api import DEST,client,database,next_preview,preview_demo,save_demo
from test_v04_api import corrected_next_preview,compare,import_payload


def test_preflight_blocks_whole_batch_then_corrected_source_imports_cleanly(client,database):
    pipeline=save_demo(client);sid,preview=next_preview(client,pipeline)
    collection=database[(DEST["database"],DEST["collection"])]=collection_with_schema(3.0)
    before=deepcopy(collection.documents)
    review=compare(client,sid,preview)
    validation=review["destination_validation"]
    assert review["summary"]=={"new":1,"changed":1,"unchanged":1,"relationship_removals":0}
    assert validation["status"]=="blocked" and validation["checked"]==2 and validation["failed"]==1
    assert validation["issues"][0]["key"]=="00103" and not validation["can_import"]
    assert not collection.writes and not collection.indexes and not collection.creates
    assert not history._path().exists()
    exported=client.get(f"/api/sessions/{sid}/export/{preview['preview_id']}/destination_validation")
    assert exported.status_code==200 and "attachment" in exported.headers["content-disposition"]
    assert exported.json()["issues"][0]["source"]["file_name"]=="students_october.csv"
    audit=client.get(f"/api/sessions/{sid}/export/{preview['preview_id']}/audit").json()
    assert audit["database_review"]["destination_validation"]["policy_hash"]
    payload=import_payload(preview,review);payload["confirm_unchecked_validation"]=True
    blocked=client.post(f"/api/sessions/{sid}/import",json=payload)
    assert blocked.status_code==409 and "No document writes" in blocked.text
    assert collection.documents==before and not collection.writes and not collection.indexes
    run=client.get("/api/imports").json()["imports"][0]
    assert run["status"]=="blocked" and run["destination_validation"]["failed"]==1
    assert run["counts"]["failed"]==0 and not run["unchecked_validation_confirmed"]
    fixed_sid,fixed_preview=corrected_next_preview(client,pipeline)
    fixed_review=compare(client,fixed_sid,fixed_preview)
    assert fixed_review["destination_validation"]["status"]=="passed" and fixed_review["destination_validation"]["checked"]==2
    imported=client.post(f"/api/sessions/{fixed_sid}/import",json=import_payload(fixed_preview,fixed_review))
    assert imported.status_code==200,imported.text
    result=imported.json()
    assert result["complete"] and result["inserted"]==1 and result["modified"]==1 and result["unchanged"]==1
    assert len(collection.documents)==3
    record=client.get(f"/api/imports/{result['run_id']}").json()
    assert record["destination_validation"]["status"]=="passed"
    assert not record["unchecked_validation_confirmed"]
    assert "issues" not in record["destination_validation"]


def test_changed_destination_rules_block_reviewed_import(client,database):
    sid,preview=preview_demo(client)
    collection=database[(DEST["database"],DEST["collection"])]=ReviewCollection([],exists=False)
    review=compare(client,sid,preview)
    assert review["destination_validation"]["status"]=="passed"
    collection.exists=True;collection.validator={"$jsonSchema":{"required":["unexpected_field"]}}
    response=client.post(f"/api/sessions/{sid}/import",json=import_payload(preview,review))
    assert response.status_code==409 and "settings or collection identity changed" in response.text
    assert not collection.writes and not collection.indexes
    assert client.get("/api/imports").json()["imports"][0]["status"]=="blocked"


def test_unavailable_check_requires_acknowledgement_and_records_choice(client,database):
    sid,preview=preview_demo(client)
    collection=database[(DEST["database"],DEST["collection"])]=ReviewCollection([],exists=False)
    collection.aggregation_available=False
    review=compare(client,sid,preview)
    assert review["destination_validation"]["status"]=="unavailable"
    response=client.post(f"/api/sessions/{sid}/import",json=import_payload(preview,review))
    assert response.status_code==409 and not collection.writes and not collection.indexes
    review=compare(client,sid,preview)
    payload=import_payload(preview,review);payload["confirm_unchecked_validation"]=True
    payload["confirm_unchecked_indexes"]=True
    imported=client.post(f"/api/sessions/{sid}/import",json=payload)
    assert imported.status_code==200,imported.text
    result=imported.json();run=client.get(f"/api/imports/{result['run_id']}").json()
    assert result["inserted"]==2 and run["unchecked_validation_confirmed"]
    assert run["destination_validation"]["status"]=="unavailable"
    assert "private server" not in json.dumps(run)


def test_operational_preflight_error_invalidates_prior_approval_and_stays_private(client,database,monkeypatch,caplog):
    sid,preview=preview_demo(client)
    collection=database[(DEST["database"],DEST["collection"])]=ReviewCollection([],exists=False)
    old=compare(client,sid,preview)
    def fail(*args,**kwargs):raise OperationFailure("private-host secret-password",code=18)
    monkeypatch.setattr(collection,"aggregate",fail)
    response=client.post(f"/api/sessions/{sid}/compare",json={"preview_id":preview["preview_id"],"destination":DEST})
    assert response.status_code==503
    assert "secret-password" not in response.text+caplog.text and "private-host" not in response.text+caplog.text
    assert not SESSIONS[sid]["comparisons"]
    assert client.post(f"/api/sessions/{sid}/import",json=import_payload(preview,old)).status_code==409
    assert not collection.writes and not history._path().exists()


def test_report_sample_does_not_truncate_download_or_audit(client,database):
    schema={"record_key":"id","fields":[{"name":"id","type":"string","required":True,"nullable":False},{"name":"gpa","type":"number"}]}
    csv="id,gpa\n"+"".join(f"{i:04d},2.9\n" for i in range(101))
    analysis=client.post("/api/analyze",files=[("files",("students.csv",csv.encode()))],data={"target_schema":json.dumps(schema)}).json()
    sid=analysis["session_id"]
    plan={"schema":schema,"reviewed":True,"mappings":[{"dataset_id":"source_1","source":name,"target":name,"confirmed":True} for name in ("id","gpa")]}
    response=client.post(f"/api/sessions/{sid}/preview",json=plan)
    assert response.status_code==200,response.text
    preview=response.json()
    collection=database[(DEST["database"],DEST["collection"])]=ReviewCollection([],exists=True)
    collection.validator={"$jsonSchema":{"properties":{"gpa":{"minimum":3.0}}}}
    validation=compare(client,sid,preview)["destination_validation"]
    assert validation["failed"]==101 and validation["issue_count"]==101 and len(validation["issues"])==100
    exported=client.get(f"/api/sessions/{sid}/export/{preview['preview_id']}/destination_validation").json()
    assert len(exported["issues"])==101 and exported["failed"]==101
    audit=client.get(f"/api/sessions/{sid}/export/{preview['preview_id']}/audit").json()
    assert len(audit["database_review"]["destination_validation"]["issues"])==101
    assert "preflight" not in audit
    assert not collection.writes


def test_full_update_read_failure_at_import_is_blocked_before_writes(client,database,monkeypatch):
    pipeline=save_demo(client);sid,preview=corrected_next_preview(client,pipeline)
    collection=database[(DEST["database"],DEST["collection"])]=collection_with_schema(3.0)
    review=compare(client,sid,preview)
    original=collection.find
    def fail_full(query,projection=None,**kwargs):
        if projection is None:raise OperationFailure("secret-password",code=13)
        return original(query,projection,**kwargs)
    monkeypatch.setattr(collection,"find",fail_full)
    response=client.post(f"/api/sessions/{sid}/import",json=import_payload(preview,review))
    assert response.status_code==409 and "No document writes" in response.text and "secret-password" not in response.text
    assert not collection.writes and not collection.indexes


def test_flat_interface_comparisons_receive_the_same_destination_check(client,database):
    from test_api import ready_import
    sid,payload=ready_import(client)
    preview={"preview_id":payload["preview_id"]}
    collection=database[(DEST["database"],DEST["collection"])]=ReviewCollection([],exists=True)
    collection.validator={"$jsonSchema":{"required":["missing_in_all_rows"]}}
    check=compare(client,sid,preview)["destination_validation"]
    assert check["status"]=="blocked" and check["failed"]==5


def test_saving_workflow_clears_prior_validation_export_and_approval(client,database):
    sid,preview=preview_demo(client);review=compare(client,sid,preview)
    response=client.post(f"/api/sessions/{sid}/pipelines",json={"preview_id":preview["preview_id"],"name":"Changed workflow context","destination":DEST})
    assert response.status_code==200,response.text
    assert client.get(f"/api/sessions/{sid}/export/{preview['preview_id']}/destination_validation").status_code==404
    audit=client.get(f"/api/sessions/{sid}/export/{preview['preview_id']}/audit").json()
    assert "destination_validation" not in audit and "database_review" not in audit
    assert client.post(f"/api/sessions/{sid}/import",json=import_payload(preview,review)).status_code==409
    assert not database[(DEST["database"],DEST["collection"])].writes
