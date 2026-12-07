import pytest
from fastapi.testclient import TestClient
from pymongo.errors import OperationFailure

from docify.api import SESSIONS, app
from docify.engine import mongo_document
from docify.merge import build_merge_preview
from comparison_support import ReviewCollection
from test_merge import merge_data

DEST={"database":"docify_demo","collection":"students_v03"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    SESSIONS.clear();monkeypatch.setenv("DOCIFY_STATE_DIR",str(tmp_path));monkeypatch.setenv("MONGODB_URI","mongodb://unused.invalid")
    with TestClient(app,base_url="http://127.0.0.1") as instance:yield instance
    SESSIONS.clear()


@pytest.fixture
def database(monkeypatch):
    import pymongo
    collections={}
    class Database:
        def __init__(self,name):self.name=name
        def __getitem__(self,name):return collections.setdefault((self.name,name),ReviewCollection([],exists=False))
    class Client:
        def __init__(self,*args,**kwargs):self.admin=self
        def __enter__(self):return self
        def close(self):pass
        def __exit__(self,*args):pass
        def command(self,name):assert name=="ping";return {"ok":1}
        def __getitem__(self,name):return Database(name)
    monkeypatch.setattr(pymongo,"MongoClient",Client)
    return collections


def preview_demo(client):
    sid=client.post("/api/merge-demo").json()["session_id"]
    _,plan=merge_data()
    response=client.post(f"/api/sessions/{sid}/merge-preview",json=plan.model_dump(by_alias=True))
    assert response.status_code==200,response.text
    return sid,response.json()


def save_demo(client):
    sid,preview=preview_demo(client)
    response=client.post(f"/api/sessions/{sid}/pipelines",json={"preview_id":preview["preview_id"],"name":"Student Enrollment Import","destination":DEST})
    assert response.status_code==200,response.text
    return response.json()


def next_preview(client,pipeline):
    sid=client.post("/api/pipeline-demo").json()["session_id"]
    matched=client.get(f"/api/sessions/{sid}/pipeline-match/{pipeline['id']}").json()
    payload={"expected_version":pipeline["version"],"bindings":{m["role_id"]:m["dataset_id"] for m in matched["matches"]},"confirmed_bindings":True,"acknowledged_drift":True}
    inspected=client.post(f"/api/sessions/{sid}/pipeline-inspect/{pipeline['id']}",json=payload)
    assert inspected.status_code==200,inspected.text
    assert inspected.json()["drift"]==[]
    applied=client.post(f"/api/sessions/{sid}/pipeline-apply/{pipeline['id']}",json=payload)
    assert applied.status_code==200,applied.text
    plan=applied.json()["merge_plan"];plan["reviewed"]=True
    preview=client.post(f"/api/sessions/{sid}/merge-preview",json=plan)
    assert preview.status_code==200,preview.text
    return sid,preview.json()


def test_saved_pipeline_uses_role_matching_and_live_api_comparison(client,database):
    pipeline=save_demo(client)
    assert client.get("/api/pipelines").json()["pipelines"][0]["id"]==pipeline["id"]
    assert client.get(f"/api/pipelines/{pipeline['id']}").json()["version"]==1
    sid,preview=next_preview(client,pipeline)
    base=build_merge_preview(*merge_data())
    collection=database[(DEST["database"],DEST["collection"])]=ReviewCollection([mongo_document(e) for e in base["accepted"]])
    response=client.post(f"/api/sessions/{sid}/compare",json={"preview_id":preview["preview_id"],"destination":DEST})
    assert response.status_code==200,response.text
    review=response.json()
    assert review["summary"]=={"new":1,"changed":1,"unchanged":1,"relationship_removals":0}
    assert review["pipeline_context"]["id"]==pipeline["id"]
    assert not collection.writes and not collection.indexes and not collection.creates
    audit=client.get(f"/api/sessions/{sid}/export/{preview['preview_id']}/audit")
    assert audit.status_code==200
    assert audit.json()["database_review"]["plan_hash"]
    assert client.get(f"/api/sessions/{sid}/export/{preview['preview_id']}/database_review").status_code==200
    payload={"preview_id":preview["preview_id"],"comparison_id":review["comparison_id"],"confirm_write":True}
    assert client.post(f"/api/sessions/{sid}/import",json=payload).status_code==409
    assert not collection.writes
    payload["confirm_changes"]=True
    imported=client.post(f"/api/sessions/{sid}/import",json=payload)
    assert imported.status_code==200,imported.text
    assert imported.json()["inserted"]==1 and imported.json()["modified"]==1 and imported.json()["unchanged"]==1
    assert len(collection.documents)==3
    assert client.post(f"/api/sessions/{sid}/import",json=payload).status_code==409
    review2=client.post(f"/api/sessions/{sid}/compare",json={"preview_id":preview["preview_id"],"destination":DEST}).json()
    assert review2["summary"]["unchanged"]==3
    writes=len(collection.writes)
    payload["comparison_id"]=review2["comparison_id"]
    result=client.post(f"/api/sessions/{sid}/import",json=payload).json()
    assert result["attempted"]==0 and len(collection.writes)==writes


def test_unreviewed_merge_is_blocked_and_reviewed_destination_is_used(client,database,monkeypatch):
    monkeypatch.setenv("DOCIFY_DATABASE","wrong_database")
    sid,preview=preview_demo(client)
    payload={"preview_id":preview["preview_id"],"confirm_write":True}
    assert client.post(f"/api/sessions/{sid}/import",json=payload).status_code==409
    review=client.post(f"/api/sessions/{sid}/compare",json={"preview_id":preview["preview_id"],"destination":DEST}).json()
    payload.update(comparison_id=review["comparison_id"],confirm_changes=True)
    result=client.post(f"/api/sessions/{sid}/import",json=payload)
    assert result.status_code==200,result.text
    assert result.json()["inserted"]==2
    assert len(database[("docify_demo","students_v03")].documents)==2
    assert not any(db=="wrong_database" for db,_ in database)


@pytest.mark.parametrize("cause",["expired","database_changed","preview_rebuilt"])
def test_stale_reviews_cannot_write(client,database,cause):
    sid,preview=preview_demo(client)
    review=client.post(f"/api/sessions/{sid}/compare",json={"preview_id":preview["preview_id"],"destination":DEST}).json()
    if cause=="expired":SESSIONS[sid]["comparisons"][review["comparison_id"]]["created"]-=601
    elif cause=="database_changed":database[("docify_demo","students_v03")].documents.append({"_id":"racer","student_id":"00101","gpa":0.0})
    else:
        _,plan=merge_data();client.post(f"/api/sessions/{sid}/merge-preview",json=plan.model_dump(by_alias=True))
    response=client.post(f"/api/sessions/{sid}/import",json={"preview_id":preview["preview_id"],"comparison_id":review["comparison_id"],"confirm_write":True,"confirm_changes":True})
    assert response.status_code in {404,409}
    collection=database[("docify_demo","students_v03")]
    assert not collection.writes and not collection.indexes and not collection.creates


def test_comparison_connection_errors_never_echo_driver_secrets(client,monkeypatch,caplog):
    import pymongo
    sid,preview=preview_demo(client)
    def fail(*args,**kwargs):raise OperationFailure("bad auth: authentication failed secret-password private-host",code=8000)
    monkeypatch.setattr(pymongo,"MongoClient",fail)
    response=client.post(f"/api/sessions/{sid}/compare",json={"preview_id":preview["preview_id"],"destination":DEST})
    assert response.status_code==503
    assert "Authentication failed" in response.text and "No document writes" in response.text
    assert "secret-password" not in response.text+caplog.text
    assert "private-host" not in response.text+caplog.text


def test_pipeline_versions_and_destination_validation(client):
    sid,preview=preview_demo(client)
    payload={"preview_id":preview["preview_id"],"name":"Workflow","destination":DEST}
    saved=client.post(f"/api/sessions/{sid}/pipelines",json=payload).json()
    payload.update(pipeline_id=saved["id"],expected_version=1)
    assert client.post(f"/api/sessions/{sid}/pipelines",json=payload).json()["version"]==2
    assert client.post(f"/api/sessions/{sid}/pipelines",json=payload).status_code==409
    assert client.get("/api/pipelines/not-valid").status_code==400
    payload={"preview_id":preview["preview_id"],"destination":{"database":"../bad","collection":"students"}}
    assert client.post(f"/api/sessions/{sid}/compare",json=payload).status_code==422


def test_pipeline_update_after_comparison_blocks_import(client,database):
    pipeline=save_demo(client)
    sid,preview=next_preview(client,pipeline)
    review=client.post(f"/api/sessions/{sid}/compare",json={"preview_id":preview["preview_id"],"destination":DEST}).json()
    # Another review session saves a new version after this comparison.
    other_sid,other_preview=preview_demo(client)
    saved=client.post(f"/api/sessions/{other_sid}/pipelines",json={"preview_id":other_preview["preview_id"],"name":pipeline["name"],"destination":DEST,"pipeline_id":pipeline["id"],"expected_version":1})
    assert saved.status_code==200,saved.text
    response=client.post(f"/api/sessions/{sid}/import",json={"preview_id":preview["preview_id"],"comparison_id":review["comparison_id"],"confirm_write":True,"confirm_changes":True})
    assert response.status_code==409 and "pipeline changed" in response.text
    collection=database[(DEST["database"],DEST["collection"])]
    assert not collection.writes and not collection.indexes and not collection.creates
