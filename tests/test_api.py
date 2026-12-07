import json

import pytest
from fastapi.testclient import TestClient

from docify.api import SESSIONS, app


@pytest.fixture
def client(monkeypatch):
    SESSIONS.clear()
    monkeypatch.delenv("MONGODB_URI", raising=False)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        yield client
    SESSIONS.clear()


def test_demo_review_preview_export_and_no_database_required(client):
    assert client.get("/").status_code == 200
    assert client.get("/docs").status_code == 200
    assert client.get("/openapi.json").json()["info"]["title"] == "Docify"
    assert client.get("/api/health").json()["mongodb_configured"] is False
    analysis = client.post("/api/demo").json()
    sid = analysis["session_id"]
    plan = {"schema": analysis["schema"], "reviewed": True, "mappings": [
        {"dataset_id": m["dataset_id"], "source": m["source"], "target": m["target"], "confirmed": True}
        for m in analysis["mappings"]]}
    response = client.post(f"/api/sessions/{sid}/preview", json=plan)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["summary"]["accepted"] == 5
    pid = result["preview_id"]
    documents = client.get(f"/api/sessions/{sid}/export/{pid}/documents")
    assert documents.status_code == 200
    assert len(documents.json()) == 5
    assert documents.json()[0]["__docify"]["source"]["location"] == "line 2"
    assert "attachment" in documents.headers["content-disposition"]
    no_mongo = client.post(f"/api/sessions/{sid}/import", json={"preview_id":pid,"confirm_write":True})
    assert no_mongo.status_code == 409
    newer = client.post(f"/api/sessions/{sid}/preview", json=plan).json()
    assert client.get(f"/api/sessions/{sid}/export/{pid}/documents").status_code == 404
    assert newer["preview_id"] != pid


def test_upload_and_cross_origin_protection(client):
    response = client.post("/api/analyze", files=[("files", ("x.csv", b"id,name\n001,Ana", "text/csv"))])
    assert response.status_code == 200
    assert response.json()["datasets"][0]["record_count"] == 1
    assert client.post("/api/demo", headers={"Origin": "https://example.test"}).status_code == 403
    assert client.get("/api/health", headers={"Host": "attacker.example"}).status_code == 400


def test_bad_schema_duplicate_header_and_discard(client):
    result = client.post("/api/analyze", files=[("files",("x.csv",b"id,id\n1,2","text/csv"))])
    assert result.status_code == 400
    sid=client.post("/api/demo").json()["session_id"]
    assert client.delete(f"/api/sessions/{sid}").status_code == 200
    assert client.post(f"/api/sessions/{sid}/suggest", json={"fields":[{"name":"id"}]}).status_code == 404


def test_schema_date_export_uses_extended_json(client):
    data = client.post("/api/analyze", files=[("files",("x.csv",b"id,born\n001,2026-01-01","text/csv"))]).json()
    plan = {"reviewed": True, "schema": {"record_key":"id", "fields":[
        {"name":"id","type":"string","required":True,"nullable":False}, {"name":"born","type":"date"}]},
        "mappings":[{"dataset_id":"source_1","source":f,"target":f,"confirmed":True} for f in ["id","born"]]}
    sid = data["session_id"]
    result = client.post(f"/api/sessions/{sid}/preview", json=plan).json()
    documents = client.get(f'/api/sessions/{sid}/export/{result["preview_id"]}/documents').json()
    assert documents[0]["born"] == {"$date":"2026-01-01T00:00:00.000Z"}


def ready_import(client):
    analysis = client.post("/api/demo").json()
    sid = analysis["session_id"]
    plan = {"schema": analysis["schema"], "reviewed": True, "mappings": [
        {"dataset_id": m["dataset_id"], "source": m["source"], "target": m["target"], "confirmed": True}
        for m in analysis["mappings"]]}
    pid = client.post(f"/api/sessions/{sid}/preview", json=plan).json()["preview_id"]
    return sid, {"preview_id": pid, "confirm_write": True}


def test_connection_error_is_actionable_private_and_retryable(client, monkeypatch, caplog):
    import pymongo
    import docify.api as api
    from pymongo.errors import OperationFailure

    monkeypatch.setenv("MONGODB_URI", "mongodb://user:private-password@private-host.test")
    events = []

    class FakeClient:
        fail_ping = True
        def __init__(self, *args, **kwargs):
            self.admin = self
        def __enter__(self):
            return self
        def close(self):
            events.append("closed")
        def __exit__(self, *args):
            self.close()
        def command(self, command):
            assert command == "ping"
            events.append("ping")
            if self.fail_ping:
                raise OperationFailure("private-password private-host.test", code=18)
        def __getitem__(self, name):
            return self

    def fake_import(*args):
        events.append("write")
        return {"complete": True, "upserted": 5}

    monkeypatch.setattr(pymongo, "MongoClient", FakeClient)
    monkeypatch.setattr(api, "import_preview", fake_import)
    sid, payload = ready_import(client)
    failed = client.post(f"/api/sessions/{sid}/import", json=payload)
    assert failed.status_code == 503
    assert "Authentication failed" in failed.json()["detail"]
    assert "code 18" in failed.json()["detail"]
    assert "No document writes" in failed.json()["detail"]
    assert events == ["ping"]
    assert SESSIONS[sid]["importing"] is False
    for secret in ("private-password", "private-host.test", "mongodb://"):
        assert secret not in failed.text + caplog.text
    FakeClient.fail_ping = False
    retried = client.post(f"/api/sessions/{sid}/import", json=payload)
    assert retried.status_code == 200
    assert retried.json()["upserted"] == 5
    assert events == ["ping", "ping", "write"]
    from docify.mongo_clients import close_clients
    close_clients()
    assert events == ["ping", "ping", "write", "closed"]


def test_import_permission_error_keeps_partial_write_warning(client, monkeypatch):
    import pymongo
    import docify.api as api
    from pymongo.errors import OperationFailure

    monkeypatch.setenv("MONGODB_URI", "mongodb://example.test")
    class FakeClient:
        def __init__(self, *args, **kwargs):
            self.admin = self
        def __enter__(self):
            return self
        def close(self):
            pass
        def __exit__(self, *args):
            pass
        def command(self, command):
            return {"ok": 1}
        def __getitem__(self, name):
            return self
    def denied(*args):
        raise OperationFailure("private data", code=13)
    monkeypatch.setattr(pymongo, "MongoClient", FakeClient)
    monkeypatch.setattr(api, "import_preview", denied)
    sid, payload = ready_import(client)
    response = client.post(f"/api/sessions/{sid}/import", json=payload)
    assert response.status_code == 503
    assert "Permission denied" in response.text
    assert "Some records may have been written" in response.text
    assert "private data" not in response.text
    assert SESSIONS[sid]["importing"] is False


@pytest.mark.parametrize("kind,code,raw,expected", [
    ("OperationFailure", 18, "private", "Authentication failed"),
    ("OperationFailure", 13, "private", "Permission denied"),
    ("DuplicateKeyError", 11000, "private", "unique index conflicts"),
    ("OperationFailure", 85, "private", "conflicts with an existing index"),
    ("OperationFailure", 86, "private", "conflicts with an existing index"),
    ("OperationFailure", 121, "private", "validator rejected"),
    ("ServerSelectionTimeoutError", None, "CERTIFICATE_VERIFY_FAILED private", "TLS certificate verification failed"),
    ("ServerSelectionTimeoutError", None, "SSL handshake failed private", "TLS connection failed"),
    ("ConfigurationError", None, "DNS NXDOMAIN private", "DNS lookup failed"),
    ("ConfigurationError", None, "unescaped password private", "connection settings are invalid"),
    ("ServerSelectionTimeoutError", None, "timed out private", "current public IP"),
    ("OperationFailure", 999, "private", "MongoDB rejected the operation"),
])
def test_mongo_error_categories_never_echo_driver_text(kind, code, raw, expected):
    from pymongo import errors
    from docify.api import mongo_failure_message

    cls = getattr(errors, kind)
    error = cls(raw, code=code) if code is not None else cls(raw)
    message = mongo_failure_message(error, "connection")
    assert expected in message
    assert kind in message
    assert "private" not in message
