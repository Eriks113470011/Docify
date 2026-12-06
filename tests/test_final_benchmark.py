from copy import deepcopy
import json
import os
from pathlib import Path

import pytest

from docify.benchmark_support import read_json, write_json
from docify.import_corpus import load_import_manifest, load_truth
from docify.import_runner import make_plan
from docify.import_workflow import audit_rows, audit_state, preview_for, projected_state
from docify.models import TargetSchema
from docify.nested_import_corpus import prepare_final_benchmark
from docify.parsers import parse_file
from docify.relatedness_corpus import RelatednessManifest, SCENARIOS, common_table, load_relatedness, prepare_relatedness
from docify.unique_check import _existing_conflicts, attach_unique_check
from comparison_support import ReviewCollection
from test_unique_check import preview, unique
from docify.comparison import ComparisonStale, compare_preview
from docify.preflight import attach_preflight
from docify.mongo import import_comparison


@pytest.fixture(scope="module")
def final_inputs(tmp_path_factory):
    output = tmp_path_factory.mktemp("final")/"inputs"
    prepare_final_benchmark(output, sizes=(40,), rows=20)
    return output


def test_all_four_scenarios_and_independent_representation_noise_axes(final_inputs):
    manifest, _ = load_relatedness(final_inputs/"relatedness/manifest.json")
    assert len(manifest.cases) == 96
    for split in ("development", "holdout"):
        cases = [c for c in manifest.cases if c.split == split]
        assert len(cases) == 48
        for s in SCENARIOS:
            assert len([c for c in cases if c.scenario == s]) == 12
        for c in cases:
            if c.split != "development": continue
            root = final_inputs/"relatedness"; truth = read_json(root/c.labels.path)
            left, rows, n = common_table(c.source.path, (root/c.source.path).read_bytes(), 5)
            right, target_rows, _ = common_table(c.target.path, (root/c.target.path).read_bytes(), 5)
            assert left == truth["source_headers"] and right == truth["target_headers"]
            assert n == 20 and len(rows) == 5
            if c.scenario == "unionable": assert len(truth["positive_pairs"]) == len(left) == len(right)
            if c.scenario == "view-unionable": assert len(truth["positive_pairs"]) < min(len(left), len(right)) and truth["logical_row_overlap"] == 0
            if c.scenario in {"joinable", "semantically-joinable"}: assert truth["logical_row_overlap"] == 10 and len(truth["positive_pairs"]) == 1
            if c.scenario == "semantically-joinable": assert truth["exact_key_overlap"] == 0
            if c.scenario == "joinable": assert truth["exact_key_overlap"] == 10
            if c.scenario in {"joinable", "semantically-joinable"}:
                source_key, target_key = truth["positive_pairs"][0]
                exact = set(r[left.index(source_key)] for r in rows)&set(r[right.index(target_key)] for r in target_rows)
                assert len(exact) == (3 if c.scenario == "joinable" else 0)


@pytest.mark.parametrize("field", ["source_group", "source", "target"])
def test_relatedness_family_and_exact_table_leakage_rejected(final_inputs, field):
    raw = read_json(final_inputs/"relatedness/manifest.json")
    a = next(c for c in raw["cases"] if c["split"] == "development")
    b = next(c for c in raw["cases"] if c["split"] == "holdout")
    b[field] = deepcopy(a[field])
    with pytest.raises(ValueError, match="cannot cross"): RelatednessManifest.model_validate(raw)


@pytest.mark.parametrize("rows", [0, 9, 1001, True])
def test_relatedness_generation_bounds(tmp_path, rows):
    with pytest.raises(ValueError): prepare_relatedness(tmp_path/"bad", rows=rows)
    assert not (tmp_path/"bad").exists()


def test_common_view_keeps_named_paths_and_atomic_ordered_arrays():
    raw = json.dumps([{"billing": {"code": "A"}, "shipping": {"code": "B"}, "items": [{"sku": "x"}, {"sku": "y"}]}]).encode()
    headers, rows, n = common_table("source.json", raw, 20)
    assert headers == ["billing.code", "shipping.code", "items"] and n == 1
    assert json.loads(rows[0][2]) == [{"sku": "x"}, {"sku": "y"}]
    assert len(rows) == 1  # no invented Cartesian products


def test_nested_gold_matches_existing_parser_converter_and_complete_state(final_inputs):
    root = final_inputs/"nested-imports"; manifest, _ = load_import_manifest(root/"manifest.json")
    for c in manifest.cases:
        if c.split != "development": continue
        ds = parse_file(c.source.path, (root/c.source.path).read_bytes(), "source")
        schema = TargetSchema.model_validate(read_json(root/c.schema_file.path))
        truth = load_truth(root, c, ds, schema)
        result = preview_for(ds, schema, {f.source: f.target for f in truth.fields})
        assert audit_rows(ds, result, truth)[0]["mismatched_rows"] == 0, c.id
        assert audit_state(projected_state(read_json(root/c.initial.path), result), read_json(root/c.final.path), schema.record_key)["correct"]
        assert any(e["document"]["items"] == [] for e in result["accepted"])
        if c.variant != "dirty-values": assert any(e["document"]["items"] is None for e in result["accepted"])
        if c.variant == "dirty-values": assert any(e["field"] == "items" for r in result["rejected"] for e in r["errors"])


@pytest.mark.parametrize("mode", ["row-wise", "batched"])
@pytest.mark.parametrize("existing,incoming,options", [
    ([{"student_id": "outside", "email": "taken"}], [{"student_id": "new", "email": "taken"}], {}),
    ([{"student_id": "outside"}], [{"student_id": "new", "email": None}], {}),
    ([{"student_id": "outside"}], [{"student_id": "new"}], {"sparse": True}),
    ([{"student_id": "outside", "email": ["array-value"]}], [{"student_id": "new", "email": "array-value"}], {}),
    ([{"student_id": "same", "email": "own", "n": 1}], [{"student_id": "same", "email": "own", "n": 2}], {}),
    ([], [{"student_id": "new", "email": "$$NOW"}], {}),
    ([], [{"student_id": "new", "email": "x"}, {"student_id": "other", "email": "x"}], {}),
])
def test_batched_conflict_outcomes_equal_original_mongodb_predicates(mode, existing, incoming, options):
    def run(selected):
        db = ReviewCollection(existing); db.index_specs.append(unique(**options))
        p = preview(*incoming); review = compare_preview(p, db); attach_preflight(p, db, review)
        attach_unique_check(p, db, review, mode=selected)
        report = dict(review["report"]["unique_validation"])
        report.pop("policy_hash")  # each independent fixture has its own collection UUID
        return report
    assert run(mode) == run("row-wise")


def test_batch_rechecks_concurrent_conflicts_before_writes():
    db = ReviewCollection(); db.index_specs.append(unique())
    p = preview({"student_id": "new", "email": "new@example.com"})
    review = compare_preview(p, db); attach_preflight(p, db, review); attach_unique_check(p, db, review, mode="batched")
    from bson import ObjectId
    db.documents.append({"_id": ObjectId(), "student_id": "racer", "email": "new@example.com"})
    with pytest.raises(ComparisonStale, match="Unique-index checks changed"): import_comparison(p, db, review)
    assert not db.writes


def test_batch_protocol_blocks_partial_server_results(monkeypatch):
    from docify import unique_check
    monkeypatch.setattr(unique_check, "_run", lambda *a: [{}])
    with pytest.raises(unique_check.CheckUnavailable, match="complete bounded"):
        _existing_conflicts(None, [{"x": {"$eq": 1}}], 100, "batched")


def test_batched_queries_keep_hits_across_boundaries_with_fewer_roundtrips():
    import time
    from bson import ObjectId
    db = ReviewCollection([{"student_id": "outside", "email": "value-120"}])
    queries = [{"$and": [{"email": {"$eq": f"value-{i}"}}, {"_id": {"$ne": ObjectId()}}]} for i in range(121)]
    before = _existing_conflicts(db, queries, time.monotonic()+30, "row-wise")
    old_calls = sum(r[0] == "aggregate" for r in db.reads); db.reads.clear()
    after = _existing_conflicts(db, queries, time.monotonic()+30, "batched")
    new_calls = sum(r[0] == "aggregate" for r in db.reads)
    assert before == after == [False]*120+[True]
    assert new_calls < old_calls/10


def test_unique_check_mode_is_part_of_frozen_plan(final_inputs):
    root = final_inputs/"nested-imports/manifest.json"
    before = make_plan(root, methods=("docify-hybrid",), unique_check_mode="row-wise")
    after = make_plan(root, methods=("docify-hybrid",), unique_check_mode="batched")
    assert before != after and {k:v for k,v in before.items() if k != "unique_check_mode"} == {k:v for k,v in after.items() if k != "unique_check_mode"}


@pytest.mark.skipif(not os.getenv("DOCIFY_TEST_EXTERNAL_RESOURCES"), reason="Prepared native Valentine resources opt-in")
def test_relatedness_gold_boundary_protocol_and_real_native_workers(final_inputs, tmp_path, monkeypatch):
    from docify import relatedness_benchmark as rb
    model = os.getenv("DOCIFY_TEST_TFIDF_MODEL")
    if not model: pytest.skip("Frozen original TF-IDF model opt-in")
    kwargs = {"resources": os.environ["DOCIFY_TEST_EXTERNAL_RESOURCES"], "model_paths": [model]}
    plan = rb.make_relatedness_plan(final_inputs/"relatedness/manifest.json", **kwargs)
    plan["cases"] = [plan["cases"][0]]
    original = rb.strict_json; events = []; scored = rb.score_benchmark_model
    def score(*a, **kw): events.append("score"); return scored(*a, **kw)
    def gold(*a, **kw):
        assert events == ["score"]; events.append("gold"); return original(*a, **kw)
    monkeypatch.setattr(rb, "score_benchmark_model", score); monkeypatch.setattr(rb, "strict_json", gold)
    result = rb.execute_relatedness({"plan": plan, "plan_sha256": rb.digest(plan), "method": "tfidf", "trial": 1})
    assert events == ["score", "gold"] and result["cases"][0]["metrics"]["unknown_pairs"] == 0
    monkeypatch.undo()
    output = tmp_path/"relatedness"
    result = rb.benchmark_relatedness(final_inputs/"relatedness/manifest.json", output=output, trials=2, **kwargs)
    assert result["case_count"] == 48 and len(result["trials"]) == 4
    assert set(result["methods"]["tfidf"]["by_scenario"]) == set(SCENARIOS)
    protocol = rb.freeze_relatedness(final_inputs/"relatedness/manifest.json", development_run=output, output=tmp_path/"frozen", trials=2)
    assert not protocol["definition"]["annotations_parsed"]
    assert not (tmp_path/"frozen/evaluation-claim.json").exists()
    with pytest.raises(ValueError, match="differs from the frozen"):
        rb.benchmark_relatedness(final_inputs/"relatedness/manifest.json", output=tmp_path/"mismatch", split="holdout", trials=1,
            protocol_path=tmp_path/"frozen/protocol.json", **kwargs)
    assert not (tmp_path/"frozen/evaluation-claim.json").exists()
    with pytest.raises(ValueError, match="requires a frozen"):
        rb.benchmark_relatedness(final_inputs/"relatedness/manifest.json", output=tmp_path/"unfrozen", split="holdout", **kwargs)


@pytest.mark.skipif(not os.getenv("DOCIFY_TEST_MONGODB_URI"), reason="Dedicated MongoDB integration opt-in")
def test_live_batched_matches_original_and_rechecks_race():
    import uuid
    from pymongo import MongoClient
    with MongoClient(os.environ["DOCIFY_TEST_MONGODB_URI"]) as client:
        name = "docify_test_"+uuid.uuid4().hex; db = client[name]
        try:
            collection = db.rows; collection.create_index("student_id", unique=True); collection.create_index("email", unique=True, sparse=True)
            collection.insert_many([{"student_id": "outside", "email": "taken"}, {"student_id": "without_email"}])
            for docs in ([{"student_id": "new", "email": "taken"}], [{"student_id": "new", "email": "free"}], [{"student_id": "outside", "email": "taken", "n": 2}], [{"student_id": "new", "email": None}]):
                p = preview(*docs); reports = []
                for mode in ("row-wise", "batched"):
                    review = compare_preview(p, collection); attach_preflight(p, collection, review); attach_unique_check(p, collection, review, mode=mode)
                    reports.append(review["report"]["unique_validation"])
                assert reports[0] == reports[1]
            p = preview({"student_id": "new", "email": "racing"}); review = compare_preview(p, collection)
            attach_preflight(p, collection, review); attach_unique_check(p, collection, review, mode="batched")
            collection.insert_one({"student_id": "racer", "email": "racing"})
            with pytest.raises(ComparisonStale): import_comparison(p, collection, review)
            assert collection.count_documents({"student_id": "new"}) == 0
        finally: client.drop_database(name)


@pytest.mark.skipif(not os.getenv("DOCIFY_TEST_IMPORT_MONGODB"), reason="Dedicated import benchmark MongoDB opt-in")
def test_live_nested_before_after_preserves_outcomes_and_profiles_stages(final_inputs, tmp_path):
    from docify.import_runner import benchmark_imports
    from docify.import_comparison import compare_import_runs
    manifest = final_inputs/"nested-imports/manifest.json"
    for mode in ("row-wise", "batched"):
        report = benchmark_imports(manifest, output=tmp_path/mode, methods=("docify-hybrid",), trials=1,
            backend="mongodb", confirm_writes=True, unique_check_mode=mode)
        own = report["methods"]["docify-hybrid"]
        assert own["database_verified_cases"] == 15
        assert own["database_stage_seconds"]["unique_validation_seconds"]["median"] > 0
        assert own["guarded_import_stage_seconds"]["unique_recheck_seconds"]["median"] > 0
        for t in report["trials"]:
            for c in t["cases"]:
                assert c["mongodb"]["cleanup"] == "owned-collections-removed"
                for arm in c["mongodb"]["arms"].values(): assert arm["replay_write_report"]["attempted"] == 0
    comparison = compare_import_runs(tmp_path/"row-wise", tmp_path/"batched", output=tmp_path/"comparison")
    assert comparison["methods"]["docify-hybrid"]["verified_cases"] == 15
    assert (tmp_path/"comparison/report.html").exists()
    # Reject an altered repetition inventory even if its summary hash is updated.
    from docify.benchmark_support import file_sha
    summary = read_json(tmp_path/"batched/summary.json", 64*1024*1024); summary["trials_per_method"] = 2
    write_json(tmp_path/"batched/summary.json", summary)
    state = read_json(tmp_path/"batched/run-state.json"); state["summary_sha256"] = file_sha(tmp_path/"batched/summary.json")
    write_json(tmp_path/"batched/run-state.json", state)
    with pytest.raises(ValueError, match="repetition"):
        compare_import_runs(tmp_path/"row-wise", tmp_path/"batched", output=tmp_path/"invalid")
