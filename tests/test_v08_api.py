import json

import pytest

from docify import api
from docify.pipeline_store import _database_path, get_pipeline, list_pipelines
from docify.pipeline_transfer import MAX_FILE_BYTES, TransferReviews
from comparison_support import ReviewCollection
from test_v03_api import DEST, client, database, next_preview, save_demo
from test_v04_api import compare, import_payload
from test_v07_api import revise


@pytest.fixture(autouse=True)
def isolated_transfer_cache(monkeypatch):
    monkeypatch.setattr(api, "PIPELINE_TRANSFERS", TransferReviews())


def preview_file(client, content, filename="workflow.bundle.json"):
    response = client.post("/api/pipeline-imports/preview", files={"file": (filename, content, "application/json")})
    assert response.status_code == 200, response.text
    return response.json()


def confirm_payload(review):
    return {"name": "Imported students", "destination": dict(DEST), "fingerprint": review["fingerprint"], "confirm_rules": True}


def test_portable_bundle_moves_to_empty_workspace_with_explicit_destination_and_no_mongodb(client, tmp_path, monkeypatch):
    original = save_demo(client)
    exported = client.get(f"/api/pipelines/{original['id']}/versions/1/bundle")
    assert exported.status_code == 200 and "attachment" in exported.headers["content-disposition"]
    assert exported.json()["format_version"] == 1 and "ana@example.test" not in exported.text
    source_root = _database_path().parent
    target_root = tmp_path / "another-installation"
    monkeypatch.setenv("DOCIFY_STATE_DIR", str(target_root)); monkeypatch.delenv("MONGODB_URI", raising=False)
    def no_mongo(*args, **kwargs): raise AssertionError("Configuration transfer must not contact MongoDB")
    monkeypatch.setattr("pymongo.MongoClient", no_mongo)
    api.SESSIONS.clear()
    review = preview_file(client, exported.content)
    assert review["checksum"] == "verified" and len(review["roles"]) == 3
    assert client.get("/api/pipelines").json()["pipelines"] == [] and not _database_path().exists()
    assert not review["definition"]["plan"]["reviewed"]
    payload = confirm_payload(review); payload["destination"] = {"database": "my_local_db", "collection": "students_from_file"}
    payload["confirm_rules"] = False
    path = f"/api/pipeline-imports/{review['review_id']}"
    assert client.post(path + "/confirm", json=payload).status_code == 400
    assert not _database_path().exists()
    payload["confirm_rules"] = True
    saved = client.post(path + "/confirm", json=payload)
    assert saved.status_code == 200, saved.text
    copied = saved.json()["pipeline"]
    assert copied["id"] != original["id"] and copied["version"] == 1
    assert copied["destination"] == payload["destination"] and copied["plan"] == original["plan"]
    assert copied["created_at"] != original["created_at"]
    assert client.get(f"/api/pipelines/{copied['id']}/versions").json()["total"] == 1
    assert client.post(path + "/confirm", json=payload).status_code == 409
    assert len(client.get("/api/pipelines").json()["pipelines"]) == 1
    monkeypatch.setenv("DOCIFY_STATE_DIR", str(source_root))
    assert get_pipeline(original["id"]).model_dump(by_alias=True) == original


def test_v07_snapshot_import_keeps_source_history_and_starts_copy_at_v1(client):
    first = save_demo(client); second = revise(client, first)
    raw = client.get(f"/api/pipelines/{first['id']}/versions/2/export").content
    review = preview_file(client, raw, "v07-rules.json")
    assert review["source_format"] == "retained_snapshot" and review["checksum"] == "not_provided" and review["source_version"] == 2
    result = client.post(f"/api/pipeline-imports/{review['review_id']}/confirm", json=confirm_payload(review))
    assert result.status_code == 200 and result.json()["pipeline"]["version"] == 1
    assert client.get(f"/api/pipelines/{first['id']}").json() == second
    assert client.get(f"/api/pipelines/{first['id']}/versions").json()["total"] == 2


def test_copied_pipeline_requires_normal_data_review_and_import_history_uses_new_identity(client, database):
    first = save_demo(client)
    bundle = client.get(f"/api/pipelines/{first['id']}/versions/1/bundle").content
    review = preview_file(client, bundle)
    copied = client.post(f"/api/pipeline-imports/{review['review_id']}/confirm", json=confirm_payload(review)).json()["pipeline"]
    collection = database.setdefault((DEST["database"], DEST["collection"]), ReviewCollection([], exists=False))
    assert not collection.writes and not collection.indexes and not collection.creates
    sid, preview = next_preview(client, copied)
    rejected = client.post(f"/api/sessions/{sid}/import", json={"preview_id": preview["preview_id"], "confirm_write": True, "confirm_changes": True})
    assert rejected.status_code == 409 and not collection.writes
    db_review = compare(client, sid, preview)
    outcome = client.post(f"/api/sessions/{sid}/import", json=import_payload(preview, db_review))
    assert outcome.status_code == 200 and outcome.json()["inserted"] == 3
    run = client.get(f"/api/imports/{outcome.json()['run_id']}").json()
    assert run["pipeline"]["id"] == copied["id"] and run["pipeline"]["version"] == 1
    assert client.get(f"/api/pipelines/{copied['id']}/versions/1/export").status_code == 200


def test_preview_does_not_change_existing_database_reviews(client, database):
    first = save_demo(client); sid, preview = next_preview(client, first); db_review = compare(client, sid, preview)
    bundle = client.get(f"/api/pipelines/{first['id']}/versions/1/bundle").content
    review = preview_file(client, bundle)
    copied = client.post(f"/api/pipeline-imports/{review['review_id']}/confirm", json=confirm_payload(review))
    assert copied.status_code == 200
    assert db_review["comparison_id"] in api.SESSIONS[sid]["comparisons"]
    assert api.SESSIONS[sid]["pipeline_context"]["id"] == first["id"]


def test_invalid_checksums_unknown_fields_and_bad_json_are_private(client, caplog):
    first = save_demo(client)
    bundle = client.get(f"/api/pipelines/{first['id']}/versions/1/bundle").json()
    bundle["definition"]["name"] = "changed"
    invalid = [json.dumps(bundle).encode(), b'{"mongodb_uri":"mongodb://private-host:secret-password"}',
               b'{"a":1,"a":2}', b'{"a":NaN}', b'{"a":1e999}', b'{"nested":' + b'[' * 1100 + b'0' + b']' * 1100 + b'}', b'x' * (MAX_FILE_BYTES + 1)]
    for raw in invalid:
        response = client.post("/api/pipeline-imports/preview", files={"file": ("rules.json", raw)})
        assert response.status_code == 400, response.text
        assert "secret-password" not in response.text + caplog.text and "private-host" not in response.text + caplog.text
    assert len(list_pipelines()) == 1 and not api.PIPELINE_TRANSFERS.items


def test_review_fingerprint_expiry_discard_and_destination_validation(client):
    first = save_demo(client); raw = client.get(f"/api/pipelines/{first['id']}/versions/1/bundle").content
    review = preview_file(client, raw); root = f"/api/pipeline-imports/{review['review_id']}"; payload = confirm_payload(review)
    assert client.get(root + "/export").json()["sha256"]
    payload["fingerprint"] = "0" * 64
    assert client.post(root + "/confirm", json=payload).status_code == 409
    payload = confirm_payload(review); payload["destination"]["database"] = "../invalid"
    assert client.post(root + "/confirm", json=payload).status_code == 422
    payload = confirm_payload(review); payload["pipeline_id"] = first["id"]
    assert client.post(root + "/confirm", json=payload).status_code == 422
    api.PIPELINE_TRANSFERS.items[review["review_id"]]["created"] -= 601
    assert client.post(root + "/confirm", json=confirm_payload(review)).status_code == 409
    review = preview_file(client, raw); root = f"/api/pipeline-imports/{review['review_id']}"
    assert client.delete(root).status_code == 200 and client.get(root + "/export").status_code == 409
    assert len(list_pipelines()) == 1


def test_failed_save_is_private_retryable_and_does_not_partially_create_pipeline(client, monkeypatch, caplog):
    import docify.pipeline_store as store
    first = save_demo(client); raw = client.get(f"/api/pipelines/{first['id']}/versions/1/bundle").content
    review = preview_file(client, raw); root = f"/api/pipeline-imports/{review['review_id']}"; original = store._insert
    def fail(*args, **kwargs): raise OSError("private-host secret-password")
    monkeypatch.setattr(store, "_insert", fail)
    response = client.post(root + "/confirm", json=confirm_payload(review))
    assert response.status_code == 503 and len(list_pipelines()) == 1
    assert "secret-password" not in response.text + caplog.text and "private-host" not in response.text + caplog.text
    assert client.get(root + "/export").status_code == 200
    monkeypatch.setattr(store, "_insert", original)
    assert client.post(root + "/confirm", json=confirm_payload(review)).status_code == 200 and len(list_pipelines()) == 2
