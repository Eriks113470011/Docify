"""V1.5 reports, process measurement and procedural holdout contracts."""
from copy import deepcopy
import csv
import io
import json
from pathlib import Path
import subprocess
import sys

import pytest

from docify.benchmark_analysis import analyze_benchmark, analyze_data, audit_predictions, load_predictions
from docify.benchmark_protocol import (consume_release, freeze_benchmark, model_inventory, open_seal,
    reserve_benchmark, sealed, verify_release, verify_reservation)
from docify.benchmark_runner import benchmark_suite
from docify.benchmark_support import RssSampler, csv_text, distribution, read_json, write_json
from docify.benchmark_worker import check_predictions
from docify.wdc_data import load_wdc, prepare_wdc
from docify.wdc_experiments import pair_metrics, train_wdc
from wdc_support import alter_labels, members, table, write_zip


@pytest.fixture(scope="module")
def fitted(tmp_path_factory):
    pytest.importorskip("sklearn")
    pytest.importorskip("psutil")
    root = tmp_path_factory.mktemp("benchmark-suite")
    prepare_wdc(write_zip(root / "corpus.zip"), output=root / "corpus")
    manifest = root / "corpus/manifest.json"
    train_wdc(manifest, kind="logistic", output=root / "model")
    return manifest, [root / "model/model.json"]


def predictions():
    rows, methods = [], {}
    for method, decisions in (("tfidf", [True, False, True, False, True, False]),
                              ("semantic", [True, True, False, False, False, True])):
        own = []
        for case in ("a", "b", "c"):
            for index, label in enumerate([1, 1, 0, 0, None, None]):
                own.append({"method": method, "table_pair": case, "split": "development",
                    "source_index": index // 2, "source_header": "<script>alert(1)</script>", "source_type": "string",
                    "target_index": index % 2, "target_header": "=FORMULA()", "target_type": "number",
                    "label": label, "score": .9 if decisions[index] else .1, "predicted": decisions[index], "confirmed": False})
        methods[method] = {"threshold": .5, **pair_metrics([r for r in own if r["label"] is not None]),
            "total_candidate_pairs": 18, "labeled_pairs": 12, "unknown_pairs": 6,
            "unknown_positive_proposals_requiring_review": 3,
            "all_positive_proposals_requiring_review": 3 + sum(r["predicted"] for r in own if r["label"] is not None)}
        rows.extend(own)
    return {"format": "docify.benchmark-suite", "split": "development", "methods": methods}, rows


def fresh_corpus(tmp_path, *, malformed_test=False):
    entries = members()
    entries["test/webtables/overlap.csv"] = table(["record_id", "amount", "note"], [["unique-overlap", "7", "new"]])
    if malformed_test:
        alter_labels(entries, "test", lambda rows: rows[1].__setitem__(5, "invalid"))
    names = ("alpha", "beta", "gamma", "delta", "overlap")
    result = {}
    for path, value in entries.items():
        for name in names:
            path = path.replace(name, "fresh-" + name)
            value = value.replace(name.encode(), ("fresh-" + name).encode())
        result[path] = value
    prepare_wdc(write_zip(tmp_path / "fresh.zip", result), output=tmp_path / "fresh")
    path = tmp_path / "fresh/manifest.json"
    manifest, _, _ = load_wdc(path)
    declarations = {"corpus_name": "Synthetic protocol fixture", "source_provenance": "Engineering fixture; not a real second benchmark",
        "labels_provenance": "Synthetic labels", "labels_status": "published-reference",
        "cases": {c.table_name: {"source_group": "source-" + c.table_name, "target_group": "target-" + c.table_name, "domain": "synthetic"} for c in manifest.cases}}
    groups = tmp_path / "groups.json"; write_json(groups, declarations)
    return path, groups


def reservation(tmp_path, fitted, **kwargs):
    path, groups = fresh_corpus(tmp_path, **kwargs)
    reserve_benchmark(path, groups_path=groups, reference_manifests=[fitted[0]], output=tmp_path / "reserved")
    return path, groups, tmp_path / "reserved/reservation.json"


def test_analysis_audits_counts_unknowns_disagreements_and_escapes(tmp_path):
    summary, rows = predictions()
    files = analyze_data(summary, rows, baseline="tfidf", bootstrap_repeats=20)
    analysis = files["analysis.json"]
    assert analysis["labeled_error_counts"]["tfidf"] == {"false_positive": 3, "false_negative": 3}
    assert analysis["disagreements"]["semantic"] == {"baseline_correct": 0, "other_correct": 6, "unresolved": 6}
    assert analysis["bootstrap"]["differences"]["semantic"]["percentile_95"] == [0.5, 0.5]
    errors = list(csv.DictReader(io.StringIO(files["errors.csv"])))
    unknown = list(csv.DictReader(io.StringIO(files["unknown-proposals.csv"])))
    assert len(errors) == 6 and len(unknown) == 6
    assert {r["label"] for r in unknown} == {""}
    assert errors[0]["target_header"] == "'=FORMULA()"
    assert "<script>" not in files["report.html"]
    assert "&lt;script&gt;" in files["report.html"]
    assert "default-src 'none'" in files["report.html"]
    assert all(r["confirmed"] == "False" for r in errors + unknown)


@pytest.mark.parametrize("change", ["duplicate", "decision", "label", "header", "count", "denominator", "split", "unknown-count", "missing-unknown", "partial-unknown", "missing-method"])
def test_analysis_rejects_inconsistent_saved_evidence(change):
    summary, rows = predictions()
    if change == "duplicate": rows.append(deepcopy(rows[0]))
    elif change == "decision": rows[0]["predicted"] = False
    elif change == "label": rows[-1]["label"] = 0
    elif change == "header": rows[-1]["source_header"] = "different"
    elif change == "count": summary["methods"]["tfidf"]["false_positive"] += 1
    elif change == "denominator": summary["methods"]["tfidf"]["f1"]["denominator"] += 1
    elif change == "split": rows[-1]["split"] = "test"
    elif change == "unknown-count": summary["methods"]["tfidf"]["unknown_positive_proposals_requiring_review"] = 0
    elif change == "missing-unknown": rows = [r for r in rows if r["label"] is not None]
    elif change == "partial-unknown": rows.pop()
    else: rows = [r for r in rows if r["method"] != "tfidf"]
    with pytest.raises(ValueError): audit_predictions(summary, rows)


def test_legacy_unknown_details_are_explicitly_unavailable():
    summary, rows = predictions(); summary["format"] = "docify.wdc-evaluation"
    files = analyze_data(summary, [r for r in rows if r["label"] is not None], baseline="tfidf", bootstrap_repeats=10)
    assert files["analysis.json"]["diagnostic_coverage"]["tfidf"]["unknown_detail_status"] == "not-recorded-in-legacy-output"
    assert "details are unavailable" in files["report.md"]
    assert len(files["unknown-proposals.csv"].splitlines()) == 1


@pytest.mark.parametrize("change", ["boolean-label", "nan", "duplicate-key", "confirmed", "long-line", "extra"])
def test_prediction_json_is_strict_and_bounded(tmp_path, change):
    _, rows = predictions(); row = rows[0]
    if change == "boolean-label": row["label"] = True
    elif change == "nan": row["score"] = float("nan")
    elif change == "confirmed": row["confirmed"] = True
    elif change == "extra": row["private"] = "unexpected"
    raw = json.dumps(row)
    if change == "duplicate-key": raw = raw[:-1] + ', "label": 0}'
    if change == "long-line": raw = " " * 65_537
    path = tmp_path / "rows.jsonl"; path.write_text(raw + "\n")
    with pytest.raises(ValueError): load_predictions(path)


def test_saved_analysis_preserves_inputs_and_never_overwrites(tmp_path):
    summary, rows = predictions(); source = tmp_path / "run"; source.mkdir()
    write_json(source / "summary.json", summary)
    check_predictions(rows, output=source / "candidate-results.jsonl")
    before = {p.name: p.read_bytes() for p in source.iterdir()}
    report = analyze_benchmark(source, output=tmp_path / "analysis", bootstrap_repeats=10)
    assert report["source_sha256"]["summary"]
    assert before == {p.name: p.read_bytes() for p in source.iterdir()}
    with pytest.raises(ValueError, match="never overwritten"):
        analyze_benchmark(source, output=tmp_path / "analysis")


def test_worker_detects_probability_or_decision_drift(tmp_path):
    _, rows = predictions(); ref = tmp_path / "ref.jsonl"
    first = check_predictions(rows, output=ref)
    assert check_predictions(rows, reference=ref)["score_sha256"] == first["score_sha256"]
    changed = deepcopy(rows); changed[0]["score"] += 1e-10
    assert check_predictions(changed, reference=ref)["maximum_score_delta_from_reference"] > 0
    changed[0]["score"] += 1e-5
    with pytest.raises(ValueError, match="changed"): check_predictions(changed, reference=ref)
    with pytest.raises(ValueError, match="count"): check_predictions(rows[:-1], reference=ref)
    with pytest.raises(FileExistsError): check_predictions(rows, output=ref)


def test_native_rss_samples_current_pages_and_distributions():
    pytest.importorskip("psutil")
    sampler = RssSampler(interval=.005)
    sampler.reset_window(); baseline = sampler.window()
    allocation = bytearray(12 * 1024 * 1024)
    assert sampler.window() >= baseline + 8 * 1024 * 1024
    result = sampler.finish()
    assert result["sampled_worker_peak_rss_bytes"] >= sampler.start_rss
    assert result["samples"] >= 4 and allocation[0] == 0
    assert distribution([1, 2, 3])["median"] == 2
    assert distribution([1])["stdev"] is None
    assert "'-danger" in csv_text([{"x": "-danger"}], ["x"])


@pytest.mark.parametrize("change", ["groups", "bytes", "coverage", "reference"])
def test_reservation_rejects_cross_role_leakage_and_incomplete_groups(tmp_path, fitted, change):
    if change in {"bytes", "reference"}:
        path = fitted[0]
        manifest, _, _ = load_wdc(path)
        d = {"corpus_name": "Existing", "source_provenance": "synthetic", "labels_provenance": "synthetic", "labels_status": "pending-review",
            "cases": {c.table_name: {"source_group": c.table_name, "target_group": c.table_name, "domain": "test"} for c in manifest.cases}}
        groups = tmp_path / "groups.json"; write_json(groups, d)
    else:
        path, groups = fresh_corpus(tmp_path); d = read_json(groups)
    if change == "groups": d["cases"]["fresh-delta"]["target_group"] = d["cases"]["fresh-alpha"]["source_group"]
    elif change == "coverage": d["cases"].pop("fresh-delta")
    if change in {"groups", "coverage"}: write_json(groups, d)
    references = [path] if change == "reference" else []
    if change == "reference":
        path, groups = fresh_corpus(tmp_path)  # no byte leakage within this corpus, but identical reference below
        references = [path]
    with pytest.raises(ValueError): reserve_benchmark(path, groups_path=groups, reference_manifests=references, output=tmp_path / "reserved")
    assert not (tmp_path / "reserved").exists()


def test_reservation_and_freeze_do_not_parse_malformed_test_annotations(tmp_path, fitted):
    path, _, reserved = reservation(tmp_path, fitted, malformed_test=True)
    freeze_benchmark(reserved, model_paths=fitted[1], baseline="logistic", output=tmp_path / "frozen")
    _, inventory = model_inventory(fitted[1])
    release = verify_release(tmp_path / "frozen/protocol.json", path, inventory, "logistic")
    assert not Path(release["exposure_path"]).exists()
    assert open_seal(reserved, "docify.benchmark-reservation")[0]["split_table_pairs"]["test"] == 2


@pytest.mark.parametrize("change", ["checksum", "schema", "groups", "counts", "manifest", "reference"])
def test_sealed_reservation_is_revalidated_at_release(tmp_path, fitted, change):
    _, _, reserved = reservation(tmp_path, fitted)
    raw = read_json(reserved); d = raw["definition"]
    if change == "checksum": raw["sha256"] = "0" * 64
    elif change == "schema": d["arbitrary"] = 1
    elif change == "groups": d["declarations"]["cases"]["fresh-delta"]["target_group"] = "source-fresh-alpha"
    elif change == "counts": d["split_table_pairs"]["test"] += 1
    elif change == "manifest": d["manifest_sha256"] = "0" * 64
    else: d["references"][0]["manifest_sha256"] = "0" * 64
    write_json(reserved, raw if change == "checksum" else sealed(d))
    with pytest.raises(ValueError): verify_reservation(reserved)


def test_pending_labels_cannot_freeze_and_baseline_is_fixed(tmp_path, fitted):
    path, groups = fresh_corpus(tmp_path); d = read_json(groups); d["labels_status"] = "pending-review"; write_json(groups, d)
    reserve_benchmark(path, groups_path=groups, reference_manifests=[], output=tmp_path / "reserved")
    reserved = tmp_path / "reserved/reservation.json"
    with pytest.raises(ValueError, match="reviewed"): freeze_benchmark(reserved, model_paths=fitted[1], baseline="logistic", output=tmp_path / "frozen")
    d["labels_status"] = "published-reference"; write_json(groups, d)
    reserve_benchmark(path, groups_path=groups, reference_manifests=[], output=tmp_path / "reserved-2")
    reserved = tmp_path / "reserved-2/reservation.json"
    with pytest.raises(ValueError, match="baseline"): freeze_benchmark(reserved, model_paths=fitted[1], baseline="tfidf", output=tmp_path / "frozen")
    freeze_benchmark(reserved, model_paths=fitted[1], baseline="logistic", output=tmp_path / "frozen")
    _, inventory = model_inventory(fitted[1])
    with pytest.raises(ValueError, match="differ"): verify_release(tmp_path / "frozen/protocol.json", path, inventory, "exact")
    release = verify_release(tmp_path / "frozen/protocol.json", path, inventory, "logistic")
    consume_release(release, tmp_path / "results")
    with pytest.raises(ValueError, match="already"): consume_release(release, tmp_path / "other")
    with pytest.raises(ValueError, match="already"): verify_release(tmp_path / "frozen/protocol.json", path, inventory, "logistic")


def test_actual_fresh_workers_preserve_predictions_and_both_measurement_modes(tmp_path, fitted):
    result = benchmark_suite(fitted[0], model_paths=fitted[1], baseline="logistic", output=tmp_path / "run", repeats=2, warmups=1, bootstrap_repeats=10)
    assert result["repeats"] == 2 and result["evaluated"]["labeled_pairs"] == 4
    assert result["official_selected_split"] == result["evaluated"]
    assert len(result["methods"]) == 5
    for method, values in result["methods"].items():
        cold, warm = (values["modes"][mode] for mode in ("cold-process", "warm-session"))
        assert cold["worker_count"] == 2 and warm["worker_count"] == 1
        assert warm["warmups_per_worker"] == 1
        assert len(cold["prediction_seconds"]["samples"]) == len(warm["prediction_seconds"]["samples"]) == 2
        assert all(p["maximum_score_delta_from_reference"] == 0 for p in cold["passes"] + warm["passes"])
        assert warm["worker_environment"]["thread_environment"]["ORT_DISABLE_TELEMETRY"] == "1"
        assert warm["scoring_sampled_peak_rss_bytes"]["max"] > 0
    assert read_json(tmp_path / "run/run-state.json")["status"] == "complete"
    rows = load_predictions(tmp_path / "run/candidate-results.jsonl")
    assert len(rows) == 30 and sum(r["label"] is None for r in rows) == 10
    assert (tmp_path / "run/report.html").exists() and (tmp_path / "run/results.csv").exists()


@pytest.mark.parametrize("kwargs", [{"repeats": True}, {"repeats": 0}, {"warmups": 6}, {"modes": ["cold-process", "cold-process"]},
    {"split": "test"}, {"split": "test", "test_purpose": "regression"}, {"test_purpose": "regression"}, {"baseline": "absent"}])
def test_invalid_or_undisclosed_test_requests_fail_before_output(tmp_path, fitted, kwargs):
    with pytest.raises(ValueError): benchmark_suite(fitted[0], model_paths=fitted[1], output=tmp_path / "run", **kwargs)
    assert not (tmp_path / "run").exists()


def test_regression_discloses_exclusions(tmp_path, fitted):
    result = benchmark_suite(fitted[0], model_paths=fitted[1], baseline="logistic", output=tmp_path / "run", split="test",
        test_purpose="regression", overlap_policy="exclude", repeats=1, modes=["cold-process"], bootstrap_repeats=10)
    assert result["purpose"] == "previously-inspected-regression"
    assert result["official_selected_split"]["table_pairs"] == 2 and result["evaluated"]["table_pairs"] == 1
    assert [c["table_pair"] for c in result["excluded_pairs"]] == ["overlap"]


def test_failed_reserved_scoring_still_consumes_exposure(tmp_path, fitted):
    path, _, reserved = reservation(tmp_path, fitted, malformed_test=True)
    freeze_benchmark(reserved, model_paths=fitted[1], baseline="logistic", output=tmp_path / "frozen")
    with pytest.raises(ValueError, match="Worker failed"):
        benchmark_suite(path, model_paths=fitted[1], baseline="logistic", output=tmp_path / "run", split="test",
            protocol_path=tmp_path / "frozen/protocol.json", repeats=1, modes=["cold-process"], bootstrap_repeats=10)
    assert read_json(tmp_path / "run/run-state.json")["status"] == "failed"
    assert (reserved.parent / "holdout-exposure.json").exists()
    assert not (tmp_path / "run/summary.json").exists()
    with pytest.raises(ValueError, match="already released"):
        benchmark_suite(path, model_paths=fitted[1], baseline="logistic", output=tmp_path / "again", split="test",
            protocol_path=tmp_path / "frozen/protocol.json", repeats=1, modes=["cold-process"])
    assert not (tmp_path / "again").exists()


def test_worker_timeout_preserves_failed_run_and_logs(tmp_path, fitted, monkeypatch):
    import docify.benchmark_runner as runner
    def timeout(*args, **kwargs): raise subprocess.TimeoutExpired(args[0], 1)
    monkeypatch.setattr(runner.subprocess, "run", timeout)
    with pytest.raises(ValueError, match="timed out"):
        benchmark_suite(fitted[0], model_paths=fitted[1], baseline="logistic", output=tmp_path / "run", repeats=1, modes=["cold-process"])
    assert read_json(tmp_path / "run/run-state.json")["status"] == "failed"
    assert (tmp_path / "run/workers/exact-cold-process-001/worker.log").exists()
    with pytest.raises(ValueError, match="never overwritten"):
        benchmark_suite(fitted[0], model_paths=fitted[1], output=tmp_path / "run")


def test_new_cli_help_exposes_measurement_and_holdout_options():
    for command in ("benchmark-suite", "analyze-benchmark", "reserve-benchmark", "freeze-benchmark"):
        result = subprocess.run([sys.executable, "-m", "docify.cli", command, "--help"], text=True, capture_output=True)
        assert result.returncode == 0 and "--output" in result.stdout


def test_valid_reserved_release_succeeds_once_with_fixed_models(tmp_path, fitted):
    path, _, reserved = reservation(tmp_path, fitted)
    freeze_benchmark(reserved, model_paths=fitted[1], baseline="logistic", output=tmp_path / "frozen")
    report = benchmark_suite(path, model_paths=fitted[1], baseline="logistic", output=tmp_path / "run", split="test",
        protocol_path=tmp_path / "frozen/protocol.json", repeats=1, modes=["cold-process"], bootstrap_repeats=10)
    assert report["purpose"] == "reserved-holdout-release"
    assert report["evaluated"]["table_pairs"] == 2 and report["excluded_pairs"] == []
    assert read_json(tmp_path / "run/run-state.json")["status"] == "complete"
    assert (reserved.parent / "holdout-exposure.json").exists()
    with pytest.raises(ValueError, match="already"):
        freeze_benchmark(reserved, model_paths=fitted[1], baseline="logistic", output=tmp_path / "refrozen")
    assert not (tmp_path / "refrozen").exists()
