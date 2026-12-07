"""Fresh product acceptance fixtures, independent of the completed holdouts."""
from copy import deepcopy
import json
from pathlib import Path

from fastapi.testclient import TestClient
import pytest
from pymongo.errors import AutoReconnect, OperationFailure

from docify import api
from docify.api import SESSIONS, app
from docify.comparison import ComparisonStale, compare_preview
from docify.mongo import import_comparison
from docify.preflight import attach_preflight
from docify.unique_check import attach_unique_check
from test_unique_check import collection, preview, unique


@pytest.fixture
def client(monkeypatch):
    SESSIONS.clear()
    monkeypatch.delenv("MONGODB_URI", raising=False)
    monkeypatch.delenv("DOCIFY_MATCHING_MODEL", raising=False)
    monkeypatch.delenv("DOCIFY_ENABLE_DEMOS", raising=False)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        yield client
    SESSIONS.clear()


def upload(client):
    return client.post("/api/analyze", files=[("files", ("records.csv", b"record_id,amount\nA-001,15\nA-002,20", "text/csv"))])


def test_real_upload_is_the_default_and_examples_are_opt_in(client, monkeypatch):
    page = client.get("/").text
    for label in ("Try the student demo", "Try the merge demo", "large preview demo", "next batch demo", "(v0.1)", "(v0.2)", "v1.6.1"):
        assert label not in page
    for route in ("demo", "merge-demo", "pipeline-demo", "preview-browser-demo"):
        assert client.post("/api/" + route).status_code == 404
        assert "/api/" + route not in client.get("/openapi.json").json()["paths"]
    assert upload(client).status_code == 200
    health = client.get("/api/health").json()
    assert health["version"] == "1.12.0" and health["limits"]["checked_writes"] == 25_000
    monkeypatch.setenv("DOCIFY_ENABLE_DEMOS", "1")
    assert client.post("/api/demo").status_code == 200


def test_progress_is_private_bounded_and_rejects_overlapping_operations(client):
    sid = upload(client).json()["session_id"]
    assert client.get(f"/api/sessions/{sid}/progress").json() == {"status": "idle"}
    update = api.workspace_progress.start(SESSIONS[sid], "import", api.LOCK)
    update("Writing reviewed documents", completed=500, total=1200, chunk=2, chunks_total=3)
    snapshot = client.get(f"/api/sessions/{sid}/progress").json()
    assert snapshot["completed"] == 500 and snapshot["elapsed_seconds"] >= 0
    assert "started" not in snapshot and "datasets" not in snapshot
    with pytest.raises(ValueError, match="Another"):
        api.workspace_progress.start(SESSIONS[sid], "comparison", api.LOCK)
    api.workspace_progress.finish(SESSIONS[sid], "needs_attention", api.LOCK)
    assert client.get(f"/api/sessions/{sid}/progress").json()["status"] == "needs_attention"
    assert client.get("/api/sessions/" + "a" * 32 + "/progress").status_code == 404


def test_reachability_is_not_inferred_from_a_configured_uri(client, monkeypatch):
    assert client.get("/api/connection").json()["configured"] is False
    monkeypatch.setenv("MONGODB_URI", "mongodb://private-user:private-password@private-host")
    class Mongo:
        def __init__(self, *args, **kwargs): self.admin = self
        def __enter__(self): return self
        def close(self):
            pass
        def __exit__(self, *args): pass
        def command(self, name): raise OperationFailure("private-password private-host", code=18)
    monkeypatch.setattr("pymongo.MongoClient", Mongo)
    response = client.get("/api/connection")
    result = response.json()
    assert result["configured"] and not result["connected"] and "Authentication failed" in result["message"]
    assert "private-password" not in response.text and "private-host" not in response.text
    monkeypatch.setattr(Mongo, "command", lambda self, name: {"ok": 1})
    assert client.get("/api/connection").json()["connected"] is True


def product_checked(plan, destination):
    review = compare_preview(plan, destination)
    attach_preflight(plan, destination, review)
    attach_unique_check(plan, destination, review, mode="batched", max_writes=25_000)
    return review


def test_whole_batch_duplicate_check_spans_write_chunks():
    documents = [{"student_id": str(i), "email": f"person-{i}@example.test"} for i in range(1105)]
    documents[-1]["email"] = documents[0]["email"]
    destination = collection(indexes=[unique()])
    plan = preview(*documents)
    review = product_checked(plan, destination)
    report = review["report"]["unique_validation"]
    assert report["status"] == "blocked" and report["conflicts"] == 2
    assert report["check_mode"] == "batched" and report["write_limit"] == 25_000
    with pytest.raises(ComparisonStale, match="Unique-index conflicts"):
        import_comparison(plan, destination, review, allow_unchecked_indexes=True)
    assert not destination.writes


def test_complete_large_review_import_and_zero_write_replay():
    plan = preview(*[{"student_id": str(i), "email": f"p-{i}@example.test"} for i in range(1105)])
    destination = collection(indexes=[unique()])
    review = product_checked(plan, destination)
    assert review["report"]["unique_validation"]["status"] == "passed"
    progress = []
    report = import_comparison(plan, destination, review, progress=lambda stage, **counts: progress.append((stage, counts)))
    assert report["complete"] and report["inserted"] == 1105 and report["chunks_completed"] == 3
    assert progress[-1][1]["completed"] == 1105
    assert max(item[1].get("chunks_total", 0) for item in progress) == 3
    original_writes = len(destination.writes)
    replay = import_comparison(plan, destination, product_checked(plan, destination))
    assert replay["complete"] and replay["attempted"] == 0 and replay["unchanged"] == 1105
    assert len(destination.writes) == original_writes


def test_large_review_rechecks_conflicts_and_preserved_fields():
    plan = preview(*[{"student_id": str(i), "email": f"p-{i}@example.test"} for i in range(1002)])
    destination = collection(indexes=[unique()])
    review = product_checked(plan, destination)
    destination.documents.append({"_id": "racer", "student_id": "outside", "email": "p-1001@example.test"})
    with pytest.raises(ComparisonStale): import_comparison(plan, destination, review)
    assert not destination.writes


def test_network_failure_keeps_prior_acknowledged_chunks_without_retry():
    plan = preview(*[{"student_id": str(i)} for i in range(4)])
    destination = collection()
    review = product_checked(plan, destination)
    original = destination.bulk_write
    calls = []
    def bulk(operations, ordered):
        calls.append(len(operations))
        if len(calls) == 2: raise AutoReconnect("private-host private-password")
        return original(operations, ordered)
    destination.bulk_write = bulk
    report = import_comparison(plan, destination, review, batch_size=2)
    assert calls == [2, 2]
    assert report["inserted"] == 2 and report["chunks_completed"] == 1
    assert not report["complete"] and not report["counts_known"] and report["acknowledgement_uncertain"]
    assert "private-host" not in json.dumps(report) and "private-password" not in json.dumps(report)


@pytest.fixture(scope="module")
def portable_models(tmp_path_factory):
    pytest.importorskip("sklearn")
    from wdc_support import write_zip
    from docify.wdc_data import prepare_wdc
    from docify.text_training import train_text_wdc
    from docify.measurement_training import train_measurements
    root = tmp_path_factory.mktemp("application-model-fixture")
    prepare_wdc(write_zip(root / "fixture.zip"), output=root / "corpus")
    manifest = root / "corpus/manifest.json"
    train_text_wdc(manifest, kind="tfidf", output=root / "text")
    train_measurements(manifest, base_model_path=root / "text/model.json", output=root / "measurements")
    return [root / "text/model.json", root / "measurements/tfidf-measurements/model.json"]


def enhanced_upload(client):
    schema = {"record_key": "record_id", "fields": [{"name": "record_id", "type": "string", "required": True, "nullable": False}, {"name": "price", "type": "number"}]}
    return client.post("/api/analyze", data={"target_schema": json.dumps(schema), "matching_method": "enhanced"}, files=[
        ("files", ("orders.csv", b"record_id,amount\nO-01,15.0\nO-02,20.0", "text/csv")),
        ("reference", ("target.csv", b"record_id,price\nREF-01,30.0\nREF-02,45.0", "text/csv"))])


def test_enhanced_requires_explicit_target_reference_and_valid_model(client, monkeypatch, tmp_path):
    response = client.post("/api/analyze", data={"matching_method": "enhanced"}, files=[("files", ("x.csv", b"id\n1"))])
    assert response.status_code == 400 and "target schema" in response.text
    assert enhanced_upload(client).status_code == 400
    path = tmp_path / "bad.json"; path.write_text('{"format":"pickle","payload":"never executed"}')
    monkeypatch.setenv("DOCIFY_MATCHING_MODEL", str(path))
    assert enhanced_upload(client).status_code == 400
    assert not SESSIONS


@pytest.mark.parametrize("index", [0, 1])
def test_portable_model_browser_suggestions_are_unapproved_and_traceable(client, monkeypatch, portable_models, index):
    monkeypatch.setenv("DOCIFY_MATCHING_MODEL", str(portable_models[index]))
    response = enhanced_upload(client)
    assert response.status_code == 200, response.text
    analysis = response.json(); sid = analysis["session_id"]
    assert len(analysis["datasets"]) == 1  # Reference examples are never source records.
    assert analysis["matching"]["sample_rows"] == 20 and len(analysis["matching"]["model_sha256"]) == 64
    assert all(not m["confirmed"] and m["review_required"] for m in analysis["mappings"])
    assert all("not a calibrated probability" in c["reason"] for m in analysis["mappings"] for c in m["candidates"])
    # A session retains the exact verified model even if server configuration changes.
    monkeypatch.setenv("DOCIFY_MATCHING_MODEL", "/does/not/exist")
    refresh = client.post(f"/api/sessions/{sid}/suggest", json=analysis["schema"])
    assert refresh.status_code == 200 and refresh.json()["matching"] == analysis["matching"]
    plan = {"schema": analysis["schema"], "reviewed": True,
            "mappings": [{"dataset_id": "source_1", "source": source, "target": target, "confirmed": True}
                         for source, target in [("record_id", "record_id"), ("amount", "price")]]}
    result = client.post(f"/api/sessions/{sid}/preview", json=plan).json()
    assert result["summary"]["accepted"] == 2
    audit = client.get(f'/api/sessions/{sid}/export/{result["preview_id"]}/audit').json()
    assert audit["matching"] == analysis["matching"]
    assert "REF-01" not in json.dumps(audit) and "coefficients" not in json.dumps(audit)
    assert "30.0" not in json.dumps(audit)


def test_manual_review_is_still_required_for_learned_proposals(client, monkeypatch, portable_models):
    monkeypatch.setenv("DOCIFY_MATCHING_MODEL", str(portable_models[0]))
    analysis = enhanced_upload(client).json()
    plan = {"schema": analysis["schema"], "reviewed": True,
            "mappings": [{k: m[k] for k in ("dataset_id", "source", "target", "confirmed")} for m in analysis["mappings"]]}
    assert client.post(f'/api/sessions/{analysis["session_id"]}/preview', json=plan).status_code == 400


def test_edited_target_schema_must_still_agree_with_reference(client, monkeypatch, portable_models):
    monkeypatch.setenv("DOCIFY_MATCHING_MODEL", str(portable_models[1]))
    analysis = enhanced_upload(client).json(); schema = deepcopy(analysis["schema"])
    schema["fields"][1]["name"] = "other"
    response = client.post(f'/api/sessions/{analysis["session_id"]}/suggest', json=schema)
    assert response.status_code == 400 and "Reference columns" in response.text


def test_enhanced_abstentions_need_an_explicit_skip_confirmation(client, monkeypatch, portable_models):
    monkeypatch.setenv("DOCIFY_MATCHING_MODEL", str(portable_models[0]))
    analysis = enhanced_upload(client).json()
    plan = {"schema": analysis["schema"], "reviewed": True, "mappings": [
        {"dataset_id": "source_1", "source": "record_id", "target": "record_id", "confirmed": True},
        {"dataset_id": "source_1", "source": "amount", "target": None, "confirmed": False}]}
    url = f'/api/sessions/{analysis["session_id"]}/preview'
    response = client.post(url, json=plan)
    assert response.status_code == 400 and "explicit skip" in response.text
    plan["mappings"][1]["confirmed"] = True
    assert client.post(url, json=plan).status_code == 200
