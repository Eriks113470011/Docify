from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
from pathlib import Path

import pytest

from docify.pipeline_models import ImportPipelineFileRequest
from docify.pipeline_store import PipelineStoreError, get_pipeline, list_pipelines, list_versions
from docify.pipeline_transfer import (MAX_FILE_BYTES, TransferReviewStale, TransferReviews,
    bundle_bytes, export_bundle, read_pipeline_file)
from test_pipelines import saved_pipeline, next_data, bind_request
from docify.pipelines import bind_pipeline


def request_for(review, **overrides):
    return ImportPipelineFileRequest(name="Copied students", destination={"database": "local_demo", "collection": "copied_students"},
                                    fingerprint=review["fingerprint"], confirm_rules=True, **overrides)


def prepared(pipeline): return read_pipeline_file(bundle_bytes(export_bundle(pipeline)))


def test_portable_round_trip_preserves_rules_but_creates_new_identity_at_v1(saved_pipeline):
    raw = bundle_bytes(export_bundle(saved_pipeline)); result = read_pipeline_file(raw)
    assert b"ana@example.test" not in raw and b"mongodb://" not in raw and b"original_json" not in raw
    assert result["checksum"] == "verified" and result["source_version"] == saved_pipeline.version
    cache = TransferReviews(); review = cache.stage(result)
    copy = cache.confirm(review["review_id"], request_for(review))
    assert copy.id != saved_pipeline.id and copy.version == 1 and copy.name == "Copied students"
    assert copy.destination.database == "local_demo" and copy.destination.collection == "copied_students"
    assert copy.plan == saved_pipeline.plan and copy.roles == saved_pipeline.roles
    assert get_pipeline(saved_pipeline.id) == saved_pipeline and list_versions(copy.id)["total"] == 1
    bound = bind_pipeline(copy, next_data(), bind_request(copy, next_data()))
    assert bound["merge_plan"]["main_dataset_id"] == "source_2"
    assert bound["pipeline"]["version"] == 1


def test_v07_snapshot_is_accepted_without_trusting_its_old_identity_or_version(saved_pipeline):
    payload = saved_pipeline.model_dump(by_alias=True); payload["version"] = 7
    result = read_pipeline_file(json.dumps(payload).encode())
    assert result["source_format"] == "retained_snapshot" and result["checksum"] == "not_provided" and result["source_version"] == 7
    cache = TransferReviews(); review = cache.stage(result)
    copy = cache.confirm(review["review_id"], request_for(review))
    assert copy.id != saved_pipeline.id and copy.version == 1 and len(list_pipelines()) == 2


def test_checksum_mismatch_and_unsupported_versions_are_rejected(saved_pipeline):
    bundle = export_bundle(saved_pipeline); bundle["definition"]["destination"]["collection"] = "tampered"
    with pytest.raises(ValueError, match="checksum"): read_pipeline_file(json.dumps(bundle).encode())
    for version in (2, True, "1"):
        bundle = export_bundle(saved_pipeline); bundle["format_version"] = version
        with pytest.raises(ValueError, match="not supported"): read_pipeline_file(json.dumps(bundle).encode())


def test_portable_export_stays_within_the_reader_byte_limit(saved_pipeline, monkeypatch):
    import docify.pipeline_transfer as module
    bundle = export_bundle(saved_pipeline); raw = bundle_bytes(bundle)
    monkeypatch.setattr(module, "MAX_FILE_BYTES", len(raw))
    assert bundle_bytes(export_bundle(saved_pipeline)) == raw
    assert read_pipeline_file(raw)["checksum"] == "verified"
    with pytest.raises(ValueError, match="2 MiB"): read_pipeline_file(raw + b" ")


@pytest.mark.parametrize("raw", [b"", b"[]", b"not json", b"\xff", b'{"a":1,"a":2}', b'{"a":NaN}', b'{"a":1e999}', b"x" * (MAX_FILE_BYTES + 1)])
def test_invalid_json_and_size_limits_fail_clearly(raw):
    with pytest.raises(ValueError): read_pipeline_file(raw)


@pytest.mark.parametrize("change", ["extra", "role_missing", "duplicate_header", "mapping_role", "mapping_header", "foreign_key", "destination_collision", "format"])
def test_invalid_transfer_wiring_or_unexpected_fields_cannot_be_saved(saved_pipeline, change):
    payload = saved_pipeline.model_dump(by_alias=True)
    if change == "extra": payload["mongodb_uri"] = "mongodb://private-host:secret-password"
    elif change == "role_missing": payload["roles"].pop()
    elif change == "duplicate_header": payload["roles"][0]["columns"].append(deepcopy(payload["roles"][0]["columns"][0]))
    elif change == "mapping_role": payload["plan"]["sources"][0]["mappings"][0]["dataset_id"] = "other"
    elif change == "mapping_header": payload["plan"]["sources"][0]["mappings"][0]["source"] = "missing"
    elif change == "foreign_key": payload["plan"]["relationships"][0]["foreign_key"] = "missing"
    elif change == "destination_collision": payload["plan"]["relationships"][0]["target"] = "student_id"
    else: payload["roles"][0]["format"] = "pickle"
    with pytest.raises(ValueError) as error: read_pipeline_file(json.dumps(payload).encode())
    assert "secret-password" not in str(error.value) and "private-host" not in str(error.value)
    assert list_pipelines()[0]["version"] == 1


def test_import_resets_approvals_ignored_uploads_and_conflict_choices(saved_pipeline):
    payload = saved_pipeline.model_dump(by_alias=True)
    payload["plan"].update(reviewed=True, ignored_datasets=["old_upload"], resolutions=[{"conflict_id": "old", "source_id": "old-row"}])
    for source in payload["plan"]["sources"]:
        for mapping in source["mappings"]: mapping["confirmed"] = True
    result = read_pipeline_file(json.dumps(payload).encode())["definition"]
    assert result.plan.reviewed is False and not result.plan.ignored_datasets and not result.plan.resolutions
    assert all(not m.confirmed for s in result.plan.sources for m in s.mappings)


def test_role_names_are_canonicalized_consistently(saved_pipeline):
    payload = saved_pipeline.model_dump(by_alias=True)
    names = {role["role_id"]: "original_" + role["role_id"] for role in payload["roles"]}
    payload["plan"]["main_dataset_id"] = names[payload["plan"]["main_dataset_id"]]
    for source in payload["plan"]["sources"]:
        source["dataset_id"] = names[source["dataset_id"]]
        for mapping in source["mappings"]: mapping["dataset_id"] = names[mapping["dataset_id"]]
    for relation in payload["plan"]["relationships"]: relation["dataset_id"] = names[relation["dataset_id"]]
    for role in payload["roles"]: role["role_id"] = names[role["role_id"]]
    definition = read_pipeline_file(json.dumps(payload).encode())["definition"]
    assert definition.plan == saved_pipeline.plan and definition.roles == saved_pipeline.roles


def test_file_hints_never_open_paths_or_urls(saved_pipeline, monkeypatch):
    payload = saved_pipeline.model_dump(by_alias=True); payload["roles"][0]["file_hint"] = "../../private-file.csv"
    def forbidden(*args, **kwargs): raise AssertionError("Transfer review must not open source files")
    monkeypatch.setattr(Path, "open", forbidden)
    assert read_pipeline_file(json.dumps(payload).encode())["definition"].roles[0].file_hint == "../../private-file.csv"


def test_review_requires_exact_fingerprint_and_explicit_confirmation(saved_pipeline):
    cache = TransferReviews(); review = cache.stage(prepared(saved_pipeline)); request = request_for(review)
    request.confirm_rules = False
    with pytest.raises(ValueError, match="explicitly confirm"): cache.confirm(review["review_id"], request)
    request.confirm_rules = True; request.fingerprint = "0" * 64
    with pytest.raises(TransferReviewStale): cache.confirm(review["review_id"], request)
    assert len(list_pipelines()) == 1


def test_expired_and_discarded_reviews_do_not_save(saved_pipeline, monkeypatch):
    import docify.pipeline_transfer as module
    clock = [0.0]; monkeypatch.setattr(module.time, "monotonic", lambda: clock[0])
    cache = TransferReviews(); review = cache.stage(prepared(saved_pipeline)); clock[0] = 601
    with pytest.raises(TransferReviewStale): cache.confirm(review["review_id"], request_for(review))
    review = cache.stage(prepared(saved_pipeline)); cache.discard(review["review_id"])
    with pytest.raises(TransferReviewStale): cache.bundle(review["review_id"])
    assert len(list_pipelines()) == 1


def test_bounded_review_cache_evicts_oldest_without_saving(saved_pipeline, monkeypatch):
    import docify.pipeline_transfer as module
    monkeypatch.setattr(module, "MAX_REVIEWS", 2)
    cache = TransferReviews(); first = cache.stage(prepared(saved_pipeline)); cache.stage(prepared(saved_pipeline)); cache.stage(prepared(saved_pipeline))
    assert len(cache.items) == 2
    with pytest.raises(TransferReviewStale): cache.bundle(first["review_id"])
    assert len(list_pipelines()) == 1


def test_concurrent_and_replayed_confirmation_creates_one_copy(saved_pipeline):
    cache = TransferReviews(); review = cache.stage(prepared(saved_pipeline)); request = request_for(review)
    def compete(_):
        try: return cache.confirm(review["review_id"], request).id
        except TransferReviewStale: return "consumed"
    with ThreadPoolExecutor(max_workers=3) as pool: results = list(pool.map(compete, range(3)))
    assert results.count("consumed") == 2 and len(list_pipelines()) == 2


def test_storage_failure_keeps_review_retryable_without_creating_copy(saved_pipeline, monkeypatch):
    import docify.pipeline_transfer as module
    cache = TransferReviews(); review = cache.stage(prepared(saved_pipeline)); original = module.save_definition
    def fail(*args, **kwargs): raise PipelineStoreError("Storage unavailable")
    monkeypatch.setattr(module, "save_definition", fail)
    with pytest.raises(PipelineStoreError): cache.confirm(review["review_id"], request_for(review))
    assert len(list_pipelines()) == 1 and cache.bundle(review["review_id"])["format_version"] == 1
    monkeypatch.setattr(module, "save_definition", original)
    assert cache.confirm(review["review_id"], request_for(review)).version == 1
