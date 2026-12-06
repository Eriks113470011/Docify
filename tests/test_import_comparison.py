from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path

import pytest

from docify.benchmark_support import read_json, write_json
from docify.evaluation import artifact_bytes, strict_json
from docify.import_corpus import ImportManifest, load_import_manifest, load_truth, prepare_import_corpus
from docify.import_matching import (COMA_METHOD, PROFILE_POLICY, RULE_METHOD, pair_input, profile_refinement,
    propose_import, raw_scores, resolve_import_mapping)
from docify.import_runner import benchmark_imports, freeze_import_comparison, make_plan
from docify.import_workflow import audit_fields, audit_rows, audit_state, canonical_state, preview_for, projected_state
from docify.matching_model import digest
from docify.models import TargetSchema
from docify.parsers import MAX_BYTES, parse_file


@pytest.fixture(scope="module")
def corpus(tmp_path_factory):
    root = tmp_path_factory.mktemp("import-inputs")/"corpus"
    prepare_import_corpus(root, sizes=(40,), seed=123)
    return root


def case_data(root, name="students-dirty-values-40"):
    manifest, _ = load_import_manifest(root/"manifest.json")
    case = next(c for c in manifest.cases if c.id == name)
    ds = parse_file(case.source.path, artifact_bytes(root, case.source, MAX_BYTES), "source_1")
    ref = parse_file(case.reference.path, artifact_bytes(root, case.reference, MAX_BYTES), "ref")
    schema = TargetSchema.model_validate(strict_json(artifact_bytes(root, case.schema_file, MAX_BYTES)))
    return case, ds, ref, schema


def repin(root, manifest, case, name):
    for item in manifest["cases"]:
        if item["id"] == case["id"]:
            item[name]["sha256"] = hashlib.sha256((root/item[name]["path"]).read_bytes()).hexdigest()
    write_json(root/"manifest.json", manifest)


def test_corpus_reproducible_grouped_and_independent_reference(corpus, tmp_path):
    other = tmp_path/"copy"
    prepare_import_corpus(other, sizes=(40,), seed=123)
    assert (other/"manifest.json").read_bytes() == (corpus/"manifest.json").read_bytes()
    manifest, _ = load_import_manifest(corpus/"manifest.json")
    assert len(manifest.cases) == 30
    assert {c.variant for c in manifest.cases} == {"clean", "renamed", "abbreviated", "role-confusion", "dirty-values"}
    groups = {}
    for case in manifest.cases:
        assert groups.setdefault(case.source_group, case.split) == case.split
    case, ds, ref, schema = case_data(corpus, "students-clean-40")
    assert set(ds.fields) != set(ref.fields)  # explicit unmatched note
    assert not {r.values[schema.record_key] for r in ds.records} & {r.values[schema.record_key] for r in ref.records}
    assert ds.fields != ref.fields  # no positional mapping oracle


@pytest.mark.parametrize("sizes", [(), (0,), (9,), (10001,), (True,), (100, 100), tuple(range(10, 16))])
def test_generation_limits_and_no_overwrite(tmp_path, sizes):
    with pytest.raises(ValueError): prepare_import_corpus(tmp_path/"invalid", sizes=sizes)
    assert not (tmp_path/"invalid").exists()


def test_existing_corpus_never_overwritten(corpus):
    before = (corpus/"manifest.json").read_bytes()
    with pytest.raises(ValueError, match="already exists"): prepare_import_corpus(corpus, sizes=(40,))
    assert (corpus/"manifest.json").read_bytes() == before


@pytest.mark.parametrize("identity", ["source_group", "source", "reference"])
def test_split_leakage_rejected(corpus, identity):
    raw = read_json(corpus/"manifest.json")
    a = next(c for c in raw["cases"] if c["split"] == "development")
    b = next(c for c in raw["cases"] if c["split"] == "holdout")
    b[identity] = deepcopy(a[identity])
    with pytest.raises(ValueError, match="cannot cross"): ImportManifest.model_validate(raw)


def test_complete_row_and_final_truth_matches_actual_shared_converter(corpus):
    manifest, _ = load_import_manifest(corpus/"manifest.json")
    for c in manifest.cases:
        if c.split != "development": continue
        case, ds, _, schema = case_data(corpus, c.id)
        labels = load_truth(corpus, case, ds, schema)
        preview = preview_for(ds, schema, {f.source: f.target for f in labels.fields})
        metrics, rows = audit_rows(ds, preview, labels)
        assert metrics["mismatched_rows"] == 0
        if case.variant == "dirty-values":
            assert {r["actual_outcome"] for r in rows} == {"accepted", "rejected", "duplicate"}
        initial = read_json(corpus/case.initial.path)
        expected = read_json(corpus/case.final.path)
        assert audit_state(projected_state(initial, preview), expected, schema.record_key)["correct"]
        assert any("retained_note" in d for d in expected)


def test_reference_parity_and_aliases_are_explicit(corpus):
    case, ds, ref, schema = case_data(corpus)
    schema.fields[0].aliases = ["privileged extra alias"]
    with pytest.raises(ValueError, match="aliases"): pair_input(case.id, ds, ref, schema, 20)
    schema.fields[0].aliases = []
    ref.records[0].values["extra"] = "not a schema field"
    with pytest.raises(ValueError, match="Reference columns"): pair_input(case.id, ds, ref, schema, 20)


def test_clipping_sampling_and_missing_native_scores(corpus):
    case, ds, ref, schema = case_data(corpus)
    ds.records[0].values[ds.fields[0]] = "x"*300
    pair, entries, _ = pair_input(case.id, ds, ref, schema, 5)
    from docify.wdc_data import parse_table
    _, rows = parse_table(entries["source.csv"])
    assert len(rows) == 5 and rows[0][0] == "x"*160
    decisions = resolve_import_mapping(pair, {}, None)
    assert all(d["target"] is None and d["candidates"] == [] and d["score"] is None for d in decisions)


def test_import_resolver_abstains_on_collision_without_wdc_assignment_change(corpus):
    case, ds, ref, schema = case_data(corpus)
    pair, entries, _ = pair_input(case.id, ds, ref, schema, 20)
    scores = {(0, 0): .9, (0, 1): .8, (1, 0): .8, (1, 1): .7}
    decisions = resolve_import_mapping(pair, scores, .55)
    assert decisions[0]["target"] == pair.right_headers[0]
    assert decisions[1]["target"] is None
    assert decisions[1]["reason"] == "target-collision-abstained"
    assert scores == {(0, 0): .9, (0, 1): .8, (1, 0): .8, (1, 1): .7}


@pytest.mark.parametrize("score", [float("nan"), float("inf"), -.1, 1.1])
def test_invalid_pair_scores_rejected(corpus, score):
    case, ds, ref, schema = case_data(corpus)
    pair, _, _ = pair_input(case.id, ds, ref, schema, 20)
    with pytest.raises(ValueError, match="invalid pair scores"): resolve_import_mapping(pair, {(0, 0): score}, None)


def test_profile_refinement_uses_format_and_conversion_not_exact_value_overlap(corpus):
    case, ds, ref, schema = case_data(corpus, "students-role-confusion-40")
    pair, entries, _ = pair_input(case.id, ds, ref, schema, 20)
    original = raw_scores(pair, entries, schema, RULE_METHOD)
    refined, details = profile_refinement(pair, entries, schema, original)
    labels = load_truth(corpus, case, ds, schema)
    before, _ = audit_fields(resolve_import_mapping(pair, original, .55), labels)
    after, _ = audit_fields(resolve_import_mapping(pair, refined, PROFILE_POLICY["minimum_score"]), labels)
    assert after["mapping_corrections"] < before["mapping_corrections"]
    assert any(not d["eligible"] for d in details)
    assert original == raw_scores(pair, entries, schema, RULE_METHOD)
    assert profile_refinement(pair, entries, schema, {}) == ({}, [])


def test_exact_skips_and_rank_denominators(corpus):
    case, ds, ref, schema = case_data(corpus, "students-clean-40")
    labels = load_truth(corpus, case, ds, schema)
    decisions = [{"source": f.source, "target": f.target, "candidates": [{"target": f.target, "score": .9}] if f.target else []} for f in labels.fields]
    metrics, _ = audit_fields(decisions, labels)
    assert metrics["mapping_corrections"] == 0
    assert metrics["fields_checked_by_oracle"] == 7
    assert metrics["positive_recall_at_1"] == {"numerator": 6, "denominator": 6, "value": 1.0}
    skipped = next(d for d in decisions if d["target"] is None)
    skipped["target"] = schema.fields[0].name
    metrics, rows = audit_fields(decisions, labels)
    assert metrics["mapping_corrections"] == 1 and metrics["false_positive"] == 1
    assert next(r for r in rows if r["source"] == skipped["source"])["correction"] == "skip"


def test_state_audit_preserves_extra_fields_and_types_and_utc_dates():
    actual = [{"_id": "server", "id": "001", "enabled": True, "date": datetime(2026, 1, 1), "__docify": {"private": "ignored"}, "keep": "existing"}]
    expected = [{"id": "001", "enabled": True, "date": {"$date": "2026-01-01T00:00:00.000Z"}, "keep": "existing"}]
    assert audit_state(actual, expected, "id")["correct"]
    assert canonical_state(actual, "id") == canonical_state(expected, "id")
    expected[0]["enabled"] = 1
    assert audit_state(actual, expected, "id")["mismatched_documents"] == 1
    with pytest.raises(ValueError, match="unique"): canonical_state(actual+actual, "id")
    from bson.int64 import Int64
    assert audit_state([{"id": Int64(2**40), "n": Int64(2**42)}], [{"id": 2**40, "n": 2**42}], "id")["correct"]
    for key in (True, "", None):
        with pytest.raises(ValueError, match="unique"): canonical_state([{"id": key}], "id")


@pytest.mark.parametrize("version", [True, "1", 1.0, 2])
def test_corpus_version_is_strict(corpus, version):
    raw = read_json(corpus/"manifest.json"); raw["format_version"] = version
    with pytest.raises(ValueError): ImportManifest.model_validate(raw)


def test_propose_import_is_unapproved_and_works_with_existing_preview(corpus, tmp_path, monkeypatch):
    import pymongo
    monkeypatch.setattr(pymongo, "MongoClient", lambda *a, **kw: pytest.fail("Proposal touched MongoDB"))
    case, ds, ref, schema = case_data(corpus, "students-clean-40")
    output = tmp_path/"proposal"
    propose_import(corpus/case.source.path, schema_path=corpus/case.schema_file.path, reference_path=corpus/case.reference.path, output=output)
    plan = read_json(output/"review-plan.json")
    assert not plan["reviewed"] and not any(m["confirmed"] for m in plan["mappings"])
    from docify.models import ReviewPlan
    with pytest.raises(ValueError, match="Review and approve"): preview_for_plan(ds, plan)
    plan["reviewed"] = True
    for m in plan["mappings"]: m["confirmed"] = True
    from docify.engine import build_preview
    assert build_preview([ds], ReviewPlan.model_validate(plan))["summary"]["accepted"] == 40
    with pytest.raises(ValueError, match="already exists"):
        propose_import(corpus/case.source.path, schema_path=corpus/case.schema_file.path, reference_path=corpus/case.reference.path, output=output)


def preview_for_plan(ds, plan):
    from docify.engine import build_preview
    from docify.models import ReviewPlan
    return build_preview([ds], ReviewPlan.model_validate(plan))


def test_annotations_consumed_only_after_unassisted_scoring_and_preview(corpus, monkeypatch):
    from docify import import_worker
    plan = make_plan(corpus/"manifest.json", methods=(RULE_METHOD,), sizes=(40,))
    plan["cases"] = ["students-clean-40"]
    events = []
    raw, preview, truth = import_worker.raw_scores, import_worker.preview_for, import_worker.load_truth
    def scored(*a, **kw): events.append("score"); return raw(*a, **kw)
    def previewed(*a, **kw): events.append("preview"); return preview(*a, **kw)
    def annotated(*a, **kw):
        assert events == ["score", "preview"]
        events.append("truth"); return truth(*a, **kw)
    monkeypatch.setattr(import_worker, "raw_scores", scored)
    monkeypatch.setattr(import_worker, "preview_for", previewed)
    monkeypatch.setattr(import_worker, "load_truth", annotated)
    result = import_worker.execute_trial({"plan": plan, "plan_sha256": digest(plan), "method": RULE_METHOD, "trial": 1})
    assert result["cases"][0]["reviewed"]["mismatched_rows"] == 0
    assert events == ["score", "preview", "truth", "preview"]


def test_wrong_oracle_document_is_detected_not_repaired(corpus, monkeypatch):
    from docify import import_worker
    plan = make_plan(corpus/"manifest.json", methods=(RULE_METHOD,))
    plan["cases"] = ["students-clean-40"]
    original = import_worker.load_truth
    def damaged(*a, **kw):
        labels = original(*a, **kw)
        labels.rows[0].document["credits"] = 999
        return labels
    monkeypatch.setattr(import_worker, "load_truth", damaged)
    with pytest.raises(ValueError, match="independently supplied business truth"):
        import_worker.execute_trial({"plan": plan, "plan_sha256": digest(plan), "method": RULE_METHOD, "trial": 1})


@pytest.mark.parametrize("setting,value", [("sample_rows", True), ("sample_rows", 0), ("batch_size", 501), ("sizes", (999,)), ("methods", ("unknown",))])
def test_plan_limits(corpus, setting, value):
    kwargs = {"methods": (RULE_METHOD,), setting: value}
    with pytest.raises(ValueError): make_plan(corpus/"manifest.json", **kwargs)


def test_subprocess_repeat_audits_and_protocol_freeze(corpus, tmp_path):
    output = tmp_path/"run"
    report = benchmark_imports(corpus/"manifest.json", methods=(RULE_METHOD,), output=output, trials=2)
    assert report["methods"][RULE_METHOD]["trial_count"] == 2
    assert report["methods"][RULE_METHOD]["database_verified_cases"] == 0
    assert len({t["outcomes_sha256"] for t in report["trials"]}) == 1
    assert "MongoDB import performance was not measured" in (output/"report.html").read_text()
    assert read_json(output/"run-state.json")["status"] == "complete"
    protocol = freeze_import_comparison(corpus/"manifest.json", development_run=output, output=tmp_path/"frozen", trials=2)
    assert protocol["definition"]["annotations_parsed"] is False
    assert protocol["definition"]["plan"]["split"] == "holdout"
    assert not set(protocol["definition"]["plan"]["source_groups"]) & set(read_json(output/"plan.json")["definition"]["source_groups"])
    with pytest.raises(ValueError, match="never overwritten"):
        benchmark_imports(corpus/"manifest.json", methods=(RULE_METHOD,), output=output, trials=2)
    with pytest.raises(ValueError, match="Frozen import protocol"):
        benchmark_imports(corpus/"manifest.json", methods=("docify-profile",), split="holdout", output=tmp_path/"bad", trials=2,
            protocol_path=tmp_path/"frozen"/"protocol.json")
    assert not (tmp_path/"bad").exists()
    with pytest.raises(ValueError, match="requires a frozen"):
        benchmark_imports(corpus/"manifest.json", methods=(RULE_METHOD,), split="holdout", output=tmp_path/"unfrozen")


def test_mongo_backend_requires_write_flag_before_connection(corpus, tmp_path, monkeypatch):
    from docify import workload_mongo
    monkeypatch.setattr(workload_mongo, "benchmark_client", lambda: pytest.fail("Connected before checking flag"))
    with pytest.raises(ValueError, match="confirm-benchmark-writes"):
        benchmark_imports(corpus/"manifest.json", methods=(RULE_METHOD,), output=tmp_path/"blocked", backend="mongodb")
    assert not (tmp_path/"blocked").exists()


def test_owned_cleanup_refuses_modified_ownership():
    from docify.import_mongo import ImportDatabase
    class Collection:
        def find_one(self, q): return {"token": "someone-else"}
    class DB:
        def __getitem__(self, name): return Collection()
        def drop_collection(self, name): pytest.fail("Unsafe cleanup")
    item = object.__new__(ImportDatabase)
    item.claimed, item.db, item.token = True, DB(), "ours"
    with pytest.raises(ValueError, match="ownership changed"): item.cleanup()


@pytest.mark.skipif(not os.getenv("DOCIFY_TEST_EXTERNAL_RESOURCES"), reason="Prepared native Valentine resources opt-in")
def test_native_coma_and_shared_refinement(corpus):
    from docify.external_resources import configure_offline_nltk
    resources = Path(os.environ["DOCIFY_TEST_EXTERNAL_RESOURCES"])
    configure_offline_nltk(resources)
    case, ds, ref, schema = case_data(corpus, "students-renamed-40")
    pair, entries, _ = pair_input(case.id, ds, ref, schema, 20)
    scores = raw_scores(pair, entries, schema, COMA_METHOD, resources=resources)
    refined, _ = profile_refinement(pair, entries, schema, scores)
    assert set(refined) <= set(scores)
    labels = load_truth(corpus, case, ds, schema)
    metrics, _ = audit_fields(resolve_import_mapping(pair, scores, None), labels)
    assert metrics["exact_mapping"]


@pytest.mark.skipif(not os.getenv("DOCIFY_TEST_IMPORT_MONGODB"), reason="Dedicated loopback MongoDB benchmark opt-in")
def test_actual_import_validation_comparison_journal_and_replay(corpus, tmp_path):
    report = benchmark_imports(corpus/"manifest.json", methods=(RULE_METHOD, "docify-profile"), output=tmp_path/"mongo",
        backend="mongodb", confirm_writes=True, trials=1, worker_timeout=180)
    assert all(m["database_verified_cases"] == 15 for m in report["methods"].values())
    for trial in report["trials"]:
        for case in trial["cases"]:
            assert case["mongodb"]["cleanup"] == "owned-collections-removed"
            assert case["mongodb"]["arms"]["reviewed"]["replay_write_report"]["attempted"] == 0
            assert case["mongodb"]["arms"]["reviewed"]["write_report"]["journal_verified"]
            assert case["mongodb"]["arms"]["reviewed"]["facts"]["correct"]
