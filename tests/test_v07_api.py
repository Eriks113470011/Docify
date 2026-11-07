import sqlite3

from docify.api import SESSIONS
from docify.pipeline_store import _database_path
from test_v03_api import DEST, client, database, next_preview, preview_demo, save_demo
from test_v04_api import compare, import_payload


def revise(client, pipeline, **changes):
    sid, preview = preview_demo(client)
    response = client.post(f"/api/sessions/{sid}/pipelines", json={"preview_id": preview["preview_id"], "name": "Revised workflow",
        "destination": DEST, "pipeline_id": pipeline["id"], "expected_version": pipeline["version"], **changes})
    assert response.status_code == 200, response.text
    return response.json()


def test_history_diff_export_and_restore_work_without_upload_session_or_mongodb(client, monkeypatch):
    first = save_demo(client); second = revise(client, first, destination={"database": "other", "collection": "students"})
    def no_mongo(*args, **kwargs): raise AssertionError("Pipeline history must not contact MongoDB")
    monkeypatch.setattr("pymongo.MongoClient", no_mongo)
    SESSIONS.clear()
    root = f"/api/pipelines/{first['id']}"
    original = client.get(root + "/versions/1").json()
    assert original == first
    listing = client.get(root + "/versions").json()
    assert listing["current_version"] == 2 and [v["version"] for v in listing["versions"]] == [2, 1]
    diff = client.get(root + "/diff?from_version=1&to_version=2").json()
    assert any(c["path"] == "/destination/database" and c["before"] == DEST["database"] and c["after"] == "other" for c in diff["changes"])
    exported = client.get(root + "/versions/1/export")
    assert exported.json() == original and "attachment" in exported.headers["content-disposition"]
    assert "ana@example.test" not in exported.text and "mongodb://" not in exported.text
    blocked = client.post(root + "/versions/1/restore", json={"expected_version": 2})
    assert blocked.status_code == 400
    restored = client.post(root + "/versions/1/restore", json={"expected_version": 2, "confirm_restore": True})
    assert restored.status_code == 200, restored.text
    data = restored.json()
    assert data["pipeline"]["version"] == 3 and data["pipeline"]["destination"] == DEST and data["restored_from"] == 1
    assert client.get(root + "/versions/1").json() == original
    assert client.get(root + "/versions/2").json() == second
    assert client.get(root).json()["version"] == 3
    assert client.get(root + "/versions").json()["versions"][0]["operation"] == "restored"
    assert client.get(root + "/diff?from_version=1&to_version=3").json()["changes"] == []
    assert client.post(root + "/versions/1/restore", json={"expected_version": 2, "confirm_restore": True}).status_code == 409


def test_restore_invalidates_all_affected_reviews_and_restored_rules_need_reapplication(client, database):
    first = save_demo(client); second = revise(client, first)
    sid, preview = next_preview(client, second); review = compare(client, sid, preview)
    other_sid, other = next_preview(client, second); other_review = compare(client, other_sid, other)
    restored = client.post(f"/api/pipelines/{first['id']}/versions/1/restore", json={"expected_version": 2, "confirm_restore": True})
    assert restored.status_code == 200, restored.text
    for identity, result, old_review in [(sid, preview, review), (other_sid, other, other_review)]:
        assert not SESSIONS[identity]["comparisons"]
        for kind in ("database_review", "destination_validation", "unique_validation"):
            assert client.get(f"/api/sessions/{identity}/export/{result['preview_id']}/{kind}").status_code == 404
        response = client.post(f"/api/sessions/{identity}/import", json=import_payload(result, old_review))
        assert response.status_code == 409 and "pipeline changed" in response.text
        stale = client.post(f"/api/sessions/{identity}/compare", json={"preview_id": result["preview_id"], "destination": DEST})
        assert stale.status_code == 409
    collection = database[(DEST["database"], DEST["collection"])]
    assert not collection.writes and not collection.indexes and not collection.creates
    fresh_sid, fresh = next_preview(client, restored.json()["pipeline"])
    fresh_review = compare(client, fresh_sid, fresh)
    assert fresh_review["pipeline_context"]["version"] == 3
    outcome = client.post(f"/api/sessions/{fresh_sid}/import", json=import_payload(fresh, fresh_review))
    assert outcome.status_code == 200 and outcome.json()["inserted"] == 3
    run = client.get(f"/api/imports/{outcome.json()['run_id']}").json()
    assert run["pipeline"]["version"] == 3
    assert client.get(f"/api/pipelines/{run['pipeline']['id']}/versions/3").status_code == 200


def test_restore_waits_for_affected_import_and_leaves_unrelated_review_usable(client, database):
    first = save_demo(client); second = revise(client, first)
    sid, preview = next_preview(client, second); review = compare(client, sid, preview)
    unrelated = save_demo(client)
    other_sid, other = next_preview(client, unrelated); other_review = compare(client, other_sid, other)
    SESSIONS[sid]["importing"] = True
    root = f"/api/pipelines/{first['id']}"
    response = client.post(root + "/versions/1/restore", json={"expected_version": 2, "confirm_restore": True})
    assert response.status_code == 409 and client.get(root).json()["version"] == 2
    assert review["comparison_id"] in SESSIONS[sid]["comparisons"]
    SESSIONS[sid]["importing"] = False
    assert client.post(root + "/versions/1/restore", json={"expected_version": 2, "confirm_restore": True}).status_code == 200
    assert other_review["comparison_id"] in SESSIONS[other_sid]["comparisons"]


def test_snapshot_integrity_error_is_private_and_does_not_create_a_new_head(client, caplog):
    first = save_demo(client); second = revise(client, first)
    with sqlite3.connect(_database_path()) as db:
        db.execute("UPDATE pipeline_versions SET document=? WHERE version=1", ('{"secret-password":"private-host"}',))
    root = f"/api/pipelines/{first['id']}"
    for response in [client.get(root + "/versions/1"), client.get(root + "/versions/1/export"),
        client.get(root + "/diff?from_version=1&to_version=2"), client.post(root + "/versions/1/restore", json={"expected_version": 2, "confirm_restore": True})]:
        assert response.status_code == 503
        assert "secret-password" not in response.text + caplog.text and "private-host" not in response.text + caplog.text
    assert client.get(root).json()["version"] == 2
    assert client.get(root + "/versions").json()["total"] == 2


def test_version_api_validation_and_missing_versions_are_clear(client):
    first = save_demo(client); root = f"/api/pipelines/{first['id']}"
    assert client.get(root + "/versions/99").status_code == 404
    assert client.get(root + "/versions/0").status_code == 422
    assert client.get(root + "/versions?limit=101").status_code == 422
    assert client.get(root + "/diff?from_version=0&to_version=1").status_code == 422
    assert client.get("/api/pipelines/not-valid/versions").status_code == 400
    assert client.post(root + "/versions/1/restore", json={"expected_version": 1, "confirm_restore": True}).status_code == 400


def test_diff_sampling_keeps_full_download(client):
    first = save_demo(client)
    from docify.pipeline_store import save_definition, get_pipeline
    from docify.pipeline_models import Pipeline
    before = get_pipeline(first["id"])
    payload = before.model_dump(by_alias=True)
    fields = payload["plan"]["sources"][0]["schema"]["fields"]
    fields.extend({"name": f"extra_{i}", "type": "string"} for i in range(150))
    large = Pipeline.model_validate(payload)
    initial = save_definition("Many optional rules", large.destination, large.plan, large.roles)
    payload = initial.model_dump(by_alias=True)
    for i, field in enumerate(payload["plan"]["sources"][0]["schema"]["fields"]): field["aliases"] = [f"alias-{i}"]
    updated = Pipeline.model_validate(payload)
    save_definition("Revised aliases", updated.destination, updated.plan, updated.roles, initial.id, 1)
    root = f"/api/pipelines/{initial.id}/diff?from_version=1&to_version=2"
    sampled = client.get(root).json(); download = client.get(root + "&download=true")
    assert sampled["change_count"] == len(download.json()["changes"]) and sampled["sample_limit"] == 100
    assert sampled["change_count"] > 100 and len(sampled["changes"]) == 100
    assert "attachment" in download.headers["content-disposition"]
