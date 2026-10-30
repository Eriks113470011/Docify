import pytest
from pymongo.errors import BulkWriteError,OperationFailure,ServerSelectionTimeoutError

from docify import history
from docify.api import SESSIONS
from docify.engine import mongo_document
from docify.merge import build_merge_preview
from comparison_support import ReviewCollection
from test_merge import merge_data
from test_v03_api import DEST,client,database,next_preview,preview_demo,save_demo
from test_write_errors import error_details
from test_pipelines import NEXT


class RejectJules(ReviewCollection):
    def bulk_write(self,operations,ordered):
        rejected=[i for i,operation in enumerate(operations) if operation._doc.get("student_id")=="00103" and operation._doc["gpa"]<3.0]
        if not rejected:return super().bulk_write(operations,ordered)
        kept=[operation for i,operation in enumerate(operations) if i not in rejected]
        result=super().bulk_write(kept,ordered)
        errors=[]
        for index in rejected:
            error=error_details("minimum",specifiedAs={"minimum":3.0},consideredValue="secret-password",consideredType="double")
            error["index"]=index;errors.append(error)
        raise BulkWriteError({"nInserted":result.inserted_count,"nMatched":result.matched_count,"nModified":result.modified_count,
                              "writeErrors":errors,"writeConcernErrors":[]})


def compare(client,sid,preview):
    response=client.post(f"/api/sessions/{sid}/compare",json={"preview_id":preview["preview_id"],"destination":DEST})
    assert response.status_code==200,response.text
    return response.json()


def import_payload(preview,review):
    return {"preview_id":preview["preview_id"],"comparison_id":review["comparison_id"],"confirm_write":True,"confirm_changes":True,"batch_size":1}


def corrected_next_preview(client,pipeline):
    files=[]
    for name in ["course_enrollments_october.xlsx","students_october.csv","home_addresses_october.json"]:
        content=(NEXT/name).read_bytes()
        if name.endswith(".csv"):content=content.replace(b",2.9\n",b",3.1\n")
        files.append(("files",(name,content)))
    analysis=client.post("/api/analyze",files=files)
    assert analysis.status_code==200,analysis.text
    sid=analysis.json()["session_id"]
    matches=client.get(f"/api/sessions/{sid}/pipeline-match/{pipeline['id']}").json()["matches"]
    payload={"expected_version":pipeline["version"],"bindings":{m["role_id"]:m["dataset_id"] for m in matches},"confirmed_bindings":True,"acknowledged_drift":True}
    applied=client.post(f"/api/sessions/{sid}/pipeline-apply/{pipeline['id']}",json=payload)
    assert applied.status_code==200,applied.text
    plan=applied.json()["merge_plan"];plan["reviewed"]=True
    preview=client.post(f"/api/sessions/{sid}/merge-preview",json=plan)
    assert preview.status_code==200,preview.text
    return sid,preview.json()


def test_partial_import_history_export_and_corrected_retry(client,database):
    pipeline=save_demo(client)
    sid,preview=next_preview(client,pipeline)
    baseline=build_merge_preview(*merge_data())
    collection=database[(DEST["database"],DEST["collection"])]=RejectJules([mongo_document(e) for e in baseline["accepted"]])
    review=compare(client,sid,preview)
    response=client.post(f"/api/sessions/{sid}/import",json=import_payload(preview,review))
    assert response.status_code==200,response.text
    report=response.json()
    assert not report["complete"] and report["modified"]==1 and report["unchanged"]==1
    assert report["history_saved"] and report["failed_total"]==1
    failure=report["failed"][0]
    assert failure["key"]=="00103" and failure["source"]["file_name"]=="students_october.csv"
    assert failure["issues"][0]["expected"]=="minimum: 3.0" and failure["issues"][0]["received_value"]==2.9
    assert "document" not in failure and "secret-password" not in response.text and "private-host" not in response.text
    run_id=report["run_id"]
    listing=client.get("/api/imports").json()
    assert listing["total"]==1 and listing["imports"][0]["status"]=="partial"
    detail=client.get(f"/api/imports/{run_id}").json()
    assert detail["pipeline"]["id"]==pipeline["id"] and detail["destination"]==DEST
    assert detail["counts"]["modified"]==1 and detail["counts"]["failed"]==1 and detail["plan_hash"]
    exported=client.get(f"/api/imports/{run_id}/failed")
    assert exported.status_code==200 and "attachment" in exported.headers["content-disposition"]
    record=exported.json()["records"][0]
    assert record["document"]["student_id"]=="00103" and record["document"]["gpa"]==2.9
    assert "$date" in record["document"]["enrollments"][0]["started"]
    assert "__docify" not in record["document"]
    client.delete(f"/api/sessions/{sid}")
    assert client.get(f"/api/imports/{run_id}").status_code==200
    assert client.get(f"/api/imports/{run_id}/failed").json()==exported.json()
    # Correct the original CSV and upload a fresh batch, keeping the validator.
    new_sid,new_preview=corrected_next_preview(client,pipeline)
    new_review=compare(client,new_sid,new_preview)
    assert new_review["summary"]["new"]==1 and new_review["summary"]["unchanged"]==2
    result=client.post(f"/api/sessions/{new_sid}/import",json=import_payload(new_preview,new_review)).json()
    assert result["complete"] and result["inserted"]==1 and result["unchanged"]==2
    assert len(collection.documents)==3
    assert next(d for d in collection.documents if d["student_id"]=="00103")["gpa"]==3.1
    rows=client.get("/api/imports").json()["imports"]
    assert [row["status"] for row in rows]==["completed","partial"]


def test_expired_review_is_recorded_as_blocked_without_document_writes(client,database):
    sid,preview=preview_demo(client);review=compare(client,sid,preview)
    SESSIONS[sid]["comparisons"][review["comparison_id"]]["created"]-=601
    response=client.post(f"/api/sessions/{sid}/import",json=import_payload(preview,review))
    assert response.status_code==409
    row=client.get("/api/imports").json()["imports"][0]
    assert row["status"]=="blocked"
    collection=database[(DEST["database"],DEST["collection"])]
    assert not collection.writes and not collection.indexes and not collection.creates


@pytest.mark.parametrize("stage",["connection","import"])
def test_driver_failures_have_durable_safe_outcomes(client,database,monkeypatch,caplog,stage):
    import pymongo
    import docify.api as api
    sid,preview=preview_demo(client);review=compare(client,sid,preview)
    def fail(*args,**kwargs):
        if stage=="connection":raise OperationFailure("secret-password private-host",code=18)
        raise ServerSelectionTimeoutError("secret-password private-host")
    if stage=="connection":monkeypatch.setattr(pymongo,"MongoClient",fail)
    else:monkeypatch.setattr(api,"import_comparison",fail)
    response=client.post(f"/api/sessions/{sid}/import",json=import_payload(preview,review))
    assert response.status_code==503
    row=client.get("/api/imports").json()["imports"][0]
    assert row["status"]==("failed" if stage=="connection" else "uncertain")
    assert row["counts"]["known"]==(stage=="connection")
    detail=client.get(f"/api/imports/{row['run_id']}")
    raw=response.text+detail.text+caplog.text+history._path().read_bytes().decode(errors="ignore")
    assert "secret-password" not in raw and "private-host" not in raw and "mongodb://" not in raw
    assert client.get(f"/api/imports/{row['run_id']}/failed").json()["records"]==[]


def test_unavailable_history_blocks_import_before_connecting(client,database,monkeypatch):
    import pymongo
    sid,preview=preview_demo(client);review=compare(client,sid,preview)
    def unavailable(*args,**kwargs):raise history.HistoryError("private path")
    monkeypatch.setattr(history,"start_run",unavailable)
    def never_connect(*args,**kwargs):raise AssertionError("Must not connect without a started journal")
    monkeypatch.setattr(pymongo,"MongoClient",never_connect)
    response=client.post(f"/api/sessions/{sid}/import",json=import_payload(preview,review))
    assert response.status_code==503 and "No document writes" in response.text and "private path" not in response.text
    assert SESSIONS[sid]["importing"] is False
    assert not database[(DEST["database"],DEST["collection"])].writes


def test_history_finish_failure_does_not_hide_acknowledged_import(client,database,monkeypatch):
    sid,preview=preview_demo(client);review=compare(client,sid,preview)
    def fail(*args,**kwargs):raise history.HistoryError("private disk error")
    monkeypatch.setattr(history,"finish_run",fail)
    response=client.post(f"/api/sessions/{sid}/import",json=import_payload(preview,review))
    assert response.status_code==200,response.text
    result=response.json()
    assert result["complete"] and result["inserted"]==2 and not result["history_saved"]
    assert result["history_warning"] and "private disk" not in response.text
    assert len(database[(DEST["database"],DEST["collection"])].documents)==2
    assert client.get(f"/api/imports/{result['run_id']}").json()["status"]=="running"


def test_preapproval_requests_do_not_create_history_and_bad_ids_are_rejected(client,database):
    sid,preview=preview_demo(client)
    assert client.post(f"/api/sessions/{sid}/import",json={"preview_id":preview["preview_id"],"confirm_write":False}).status_code==400
    assert client.get("/api/imports").json()["total"]==0
    assert client.get("/api/imports/invalid").status_code==400
    assert client.get("/api/imports/"+"a"*32).status_code==404
    assert client.get("/api/imports?limit=101").status_code==422
    assert client.get("/api/imports?offset=-1").status_code==422


def test_legacy_flat_import_is_also_journaled(client,database,monkeypatch):
    import docify.api as api
    from test_api import ready_import
    sid,payload=ready_import(client)
    monkeypatch.setattr(api,"import_preview",lambda *args:{"complete":True,"upserted":5,"attempted":5})
    response=client.post(f"/api/sessions/{sid}/import",json=payload)
    assert response.status_code==200,response.text
    run=client.get(f"/api/imports/{response.json()['run_id']}").json()
    assert run["mode"]=="flat" and run["counts"]["upserted"]==5 and run["pipeline"] is None


def test_write_concern_error_stays_uncertain_without_guessed_rejected_records(client,database):
    class ConcernCollection(ReviewCollection):
        def bulk_write(self,operations,ordered):
            result=super().bulk_write(operations,ordered)
            raise BulkWriteError({"nInserted":result.inserted_count,"nMatched":result.matched_count,"nModified":result.modified_count,
                                  "writeErrors":[],"writeConcernErrors":[{"code":64,"errmsg":"secret-password private-host"}]})
    sid,preview=preview_demo(client)
    database[(DEST["database"],DEST["collection"])]=ConcernCollection([],exists=False)
    review=compare(client,sid,preview)
    response=client.post(f"/api/sessions/{sid}/import",json=import_payload(preview,review))
    assert response.status_code==200,response.text
    report=response.json()
    assert report["acknowledgement_uncertain"] and not report["complete"] and report["failed_total"]==0
    run=client.get(f"/api/imports/{report['run_id']}").json()
    assert run["status"]=="uncertain"
    assert client.get(f"/api/imports/{report['run_id']}/failed").json()["records"]==[]
    assert "secret-password" not in response.text and "private-host" not in response.text
