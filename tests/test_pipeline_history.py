from concurrent.futures import ThreadPoolExecutor
import json
import sqlite3

import pytest

from docify.merge import build_merge_preview
from docify.pipeline_models import Pipeline
from docify.pipeline_store import (PipelineConflict, PipelineStoreError, _database_path, compare_versions,
    get_pipeline, get_pipeline_version, list_pipelines, list_versions, restore_version)
from docify.pipelines import save_pipeline
from test_merge import merge_data
from test_pipelines import saved_pipeline


def update(pipeline, name="Revised", destination=None, plan_change=None):
    datasets, plan = merge_data()
    if plan_change: plan_change(plan)
    return save_pipeline(build_merge_preview(datasets, plan), datasets, name, destination or pipeline.destination.model_dump(), pipeline.id, pipeline.version)


def legacy(tmp_path, saved_pipeline, version=7):
    payload = {**saved_pipeline.model_dump(by_alias=True), "version": version}
    path = tmp_path / "pipelines" / (saved_pipeline.id + ".json")
    path.parent.mkdir(); path.write_text(json.dumps(payload))
    _database_path().unlink()
    return path, Pipeline.model_validate(payload)


def test_save_retains_exact_prior_definition_and_restores_as_new_head(saved_pipeline):
    original = saved_pipeline.model_dump(by_alias=True)
    second = update(saved_pipeline, destination={"database": "test_db", "collection": "revised_students"})
    assert get_pipeline_version(second.id, 1).model_dump(by_alias=True) == original
    history = list_versions(second.id)
    assert [v["version"] for v in history["versions"]] == [2, 1]
    assert history["current_version"] == 2 and history["total"] == 2
    restored = restore_version(second.id, 1, 2, True)
    assert restored.version == 3 and restored.destination == saved_pipeline.destination
    assert restored.created_at == saved_pipeline.created_at
    assert restored.plan == saved_pipeline.plan and restored.roles == saved_pipeline.roles
    assert get_pipeline_version(second.id, 1).model_dump(by_alias=True) == original
    assert get_pipeline_version(second.id, 2) == second
    assert get_pipeline(second.id) == restored
    assert list_versions(second.id)["versions"][0]["restored_from"] == 1
    assert compare_versions(second.id, 1, 3)["change_count"] == 0


def test_restore_requires_confirmation_and_current_head_version(saved_pipeline):
    second = update(saved_pipeline)
    with pytest.raises(ValueError, match="Explicitly confirm"): restore_version(second.id, 1, 2)
    with pytest.raises(PipelineConflict): restore_version(second.id, 1, 1, True)
    with pytest.raises(ValueError, match="earlier retained"): restore_version(second.id, 2, 2, True)
    with pytest.raises(FileNotFoundError): restore_version(second.id, 99, 2, True)
    assert get_pipeline(second.id).version == 2 and list_versions(second.id)["total"] == 2


def test_diff_identifies_changed_name_destination_and_field_rule(saved_pipeline):
    def change(plan): plan.sources[0].schema_.fields[-1].required = True
    second = update(saved_pipeline, plan_change=change, destination={"database": "test_db", "collection": "other"})
    diff = compare_versions(second.id, 1, 2)
    paths = {c["path"] for c in diff["changes"]}
    assert {"/name", "/destination/database", "/destination/collection"} <= paths
    rule = next(c for c in diff["changes"] if c["path"].endswith("/required"))
    assert rule["before"] is False and rule["after"] is True
    assert not any(c["path"] in {"/version", "/created_at", "/updated_at", "/id"} for c in diff["changes"])
    assert compare_versions(second.id, 2, 2)["changes"] == []


def test_read_only_legacy_history_does_not_create_or_rewrite_files(saved_pipeline, tmp_path):
    path, prior = legacy(tmp_path, saved_pipeline)
    original = path.read_bytes(); before = path.stat().st_mtime_ns
    assert get_pipeline(prior.id) == prior and list_pipelines()[0]["version"] == 7
    history = list_versions(prior.id)
    assert history["total"] == 1 and history["earliest_version"] == 7
    assert history["versions"][0]["operation"] == "legacy"
    assert get_pipeline_version(prior.id, 7) == prior
    with pytest.raises(FileNotFoundError, match="not retained"): get_pipeline_version(prior.id, 1)
    assert not _database_path().exists() and path.read_bytes() == original and path.stat().st_mtime_ns == before
    updated = update(prior)
    assert updated.version == 8 and list_versions(prior.id)["total"] == 2
    assert get_pipeline_version(prior.id, 7) == prior
    assert path.read_bytes() == original
    assert [p["id"] for p in list_pipelines()] == [prior.id]
    assert restore_version(prior.id, 7, 8, True).version == 9


def test_legacy_migration_and_new_snapshot_roll_back_together(saved_pipeline, tmp_path, monkeypatch):
    import docify.pipeline_store as store
    path, prior = legacy(tmp_path, saved_pipeline)
    before = path.read_bytes(); original = store._insert
    def fail_new(db, pipeline, operation, restored_from=None):
        if operation == "saved": raise OSError("private-path secret-password")
        original(db, pipeline, operation, restored_from)
    monkeypatch.setattr(store, "_insert", fail_new)
    with pytest.raises(PipelineStoreError) as error: update(prior)
    assert "private-path" not in str(error.value)
    assert get_pipeline(prior.id).version == 7 and path.read_bytes() == before
    with sqlite3.connect(_database_path()) as db: assert db.execute("SELECT count(*) FROM pipeline_versions").fetchone()[0] == 0
    monkeypatch.setattr(store, "_insert", original)
    assert update(prior).version == 8


def test_independent_connections_cannot_overwrite_each_others_next_version(saved_pipeline):
    second = update(saved_pipeline)
    def compete(_):
        try: return restore_version(second.id, 1, 2, True).version
        except PipelineConflict: return "stale"
    with ThreadPoolExecutor(max_workers=4) as pool: outcomes = list(pool.map(compete, range(4)))
    assert outcomes.count(3) == 1 and outcomes.count("stale") == 3
    assert list_versions(second.id)["total"] == 3
    assert get_pipeline_version(second.id, 2) == second


def test_snapshot_checksum_failure_blocks_read_and_restore(saved_pipeline):
    second = update(saved_pipeline)
    with sqlite3.connect(_database_path()) as db:
        document = db.execute("SELECT document FROM pipeline_versions WHERE version=1").fetchone()[0]
        db.execute("UPDATE pipeline_versions SET document=? WHERE version=1", (document.replace("Student Enrollment", "Changed Enrollment"),))
    with pytest.raises(PipelineStoreError, match="integrity"): get_pipeline_version(second.id, 1)
    with pytest.raises(PipelineStoreError, match="integrity"): restore_version(second.id, 1, 2, True)
    assert get_pipeline(second.id) == second and list_versions(second.id)["total"] == 2


def test_limits_fail_without_changing_existing_snapshots(saved_pipeline, monkeypatch):
    import docify.pipeline_store as store
    monkeypatch.setattr(store, "MAX_VERSIONS", 1)
    with pytest.raises(ValueError, match="retained versions"): update(saved_pipeline)
    assert get_pipeline(saved_pipeline.id) == saved_pipeline
    monkeypatch.setattr(store, "MAX_VERSIONS", 100)
    current_bytes = len(store._payload(saved_pipeline)[0].encode("utf-8"))
    monkeypatch.setattr(store, "MAX_SNAPSHOT_BYTES", current_bytes + 10)
    with pytest.raises(ValueError, match="2 MiB"): update(saved_pipeline, name="x" * 100)
    monkeypatch.setattr(store, "MAX_SNAPSHOT_BYTES", 2 * 1024 * 1024)
    assert list_versions(saved_pipeline.id)["total"] == 1


def test_version_listing_pagination_does_not_omit_or_duplicate_snapshots(saved_pipeline):
    for _ in range(3): saved_pipeline = update(saved_pipeline)
    first = list_versions(saved_pipeline.id, 2, 0); second = list_versions(saved_pipeline.id, 2, first["next_offset"])
    assert [v["version"] for v in first["versions"] + second["versions"]] == [4, 3, 2, 1]
    assert second["next_offset"] is None and not list_versions(saved_pipeline.id, 2, 99)["versions"]


def test_pipeline_history_reads_survive_a_fresh_process(saved_pipeline):
    second = update(saved_pipeline); restored = restore_version(second.id, 1, 2, True)
    import subprocess, sys
    code = "from docify.pipeline_store import get_pipeline,list_versions;import sys; p=get_pipeline(sys.argv[1]); print(p.version,list_versions(p.id)['total'])"
    result = subprocess.run([sys.executable, "-c", code, restored.id], text=True, capture_output=True, check=True)
    assert result.stdout.strip() == "3 3"


@pytest.mark.parametrize("value", ["../escape", "invalid", "x" * 32])
def test_history_identifiers_cannot_escape_storage(value):
    with pytest.raises(ValueError, match="identifier"): list_versions(value)
    with pytest.raises(ValueError, match="identifier"): restore_version(value, 1, 2, True)


def test_invalid_legacy_payload_and_corrupt_database_fail_closed(saved_pipeline, tmp_path):
    path, prior = legacy(tmp_path, saved_pipeline)
    path.write_text("{ private secret-password")
    with pytest.raises(PipelineStoreError) as error: get_pipeline(prior.id)
    assert "secret-password" not in str(error.value)
    _database_path().write_bytes(b"private-host corrupt database")
    with pytest.raises(PipelineStoreError) as error: list_versions(prior.id)
    assert "private-host" not in str(error.value)
