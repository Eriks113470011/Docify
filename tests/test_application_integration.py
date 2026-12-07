"""Opt-in product acceptance on owned, disposable MongoDB namespaces."""
import json
import os
import uuid

from fastapi.testclient import TestClient
import pytest

from docify.api import SESSIONS, app

pytestmark = pytest.mark.skipif(not os.getenv("DOCIFY_TEST_MONGODB_URI"), reason="No opt-in MongoDB test URI configured")


@pytest.fixture
def live(monkeypatch):
    from pymongo import MongoClient
    uri = os.environ["DOCIFY_TEST_MONGODB_URI"]
    name = "docify_test_" + uuid.uuid4().hex
    monkeypatch.setenv("MONGODB_URI", uri)
    SESSIONS.clear()
    with MongoClient(uri, serverSelectionTimeoutMS=5000, tz_aware=True) as mongo, TestClient(app, base_url="http://127.0.0.1") as client:
        collection = mongo[name]["records"]
        collection.create_index("student_id", unique=True)
        collection.create_index("email", unique=True)
        try:
            yield client, collection, {"database": name, "collection": "records"}
        finally:
            mongo.drop_database(name)
            SESSIONS.clear()


def ready(client, count, *, duplicate=False):
    rows = [f"{i},person-{i}@example.test" for i in range(count)]
    if duplicate: rows[-1] = f"{count-1},person-0@example.test"
    raw = ("student_id,email\n" + "\n".join(rows)).encode()
    schema = {"record_key": "student_id", "fields": [
        {"name": "student_id", "type": "string", "required": True, "nullable": False}, {"name": "email", "type": "string"}]}
    response = client.post("/api/analyze", data={"target_schema": json.dumps(schema)}, files=[("files", ("people.csv", raw, "text/csv"))])
    assert response.status_code == 200, response.text
    sid = response.json()["session_id"]
    plan = {"schema": schema, "reviewed": True, "mappings": [
        {"dataset_id": "source_1", "source": field, "target": field, "confirmed": True} for field in ("student_id", "email")]}
    response = client.post(f"/api/sessions/{sid}/preview", json=plan)
    assert response.status_code == 200, response.text
    return sid, response.json()["preview_id"]


@pytest.mark.parametrize("count", [1105, 25_000])
def test_live_whole_batch_review_chunked_import_and_unchanged_replay(live, count):
    client, collection, destination = live
    sid, pid = ready(client, count)
    response = client.post(f"/api/sessions/{sid}/compare", json={"preview_id": pid, "destination": destination})
    assert response.status_code == 200, response.text
    review = response.json()
    assert review["unique_validation"]["status"] == "passed", review["unique_validation"]
    assert review["unique_validation"]["planned_documents"] == count
    payload = {"preview_id": pid, "comparison_id": review["comparison_id"], "confirm_changes": True, "confirm_write": True}
    response = client.post(f"/api/sessions/{sid}/import", json=payload)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["complete"] and result["inserted"] == count
    assert result["chunks_completed"] == (count + 499) // 500
    assert collection.count_documents({}) == count
    history = client.get("/api/imports").json()
    assert history["total"] == 1 and history["imports"][0]["status"] == "completed"
    assert client.get(f"/api/sessions/{sid}/progress").json()["status"] == "completed"
    review = client.post(f"/api/sessions/{sid}/compare", json={"preview_id": pid, "destination": destination}).json()
    response = client.post(f"/api/sessions/{sid}/import", json={**payload, "comparison_id": review["comparison_id"]})
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["complete"] and result["attempted"] == 0 and result["unchanged"] == count
    assert collection.count_documents({}) == count


def test_live_duplicate_in_distant_chunks_blocks_all_writes(live):
    client, collection, destination = live
    sid, pid = ready(client, 1105, duplicate=True)
    response = client.post(f"/api/sessions/{sid}/compare", json={"preview_id": pid, "destination": destination})
    assert response.status_code == 200, response.text
    review = response.json()
    assert review["unique_validation"]["status"] == "blocked" and review["unique_validation"]["conflicts"] == 2
    response = client.post(f"/api/sessions/{sid}/import", json={"preview_id": pid, "comparison_id": review["comparison_id"],
        "confirm_changes": True, "confirm_write": True, "confirm_unchecked_indexes": True})
    assert response.status_code == 409
    assert collection.count_documents({}) == 0
