"""Shared inputs, sparse native evidence and offline external execution."""
from copy import deepcopy
import hashlib
import io
import json
import os
from pathlib import Path
from types import SimpleNamespace
import zipfile

import pytest

from docify.external_benchmark import benchmark_external
from docify.external_matching import CONFIGURATIONS, external_scores, prediction_rows, sampled_entries, summarize
from docify.external_reports import publish_reports
from docify.external_resources import extract_resource, package_identity, prepare_external_resources, verify_resources
from docify.external_worker import check_rows
from docify.wdc_data import collect_pairs, load_wdc, parse_table, prepare_wdc
from docify.wdc_experiments import train_wdc
from wdc_support import table, write_zip


@pytest.fixture
def corpus(tmp_path):
    prepare_wdc(write_zip(tmp_path / "corpus.zip"), output=tmp_path / "corpus")
    return tmp_path / "corpus/manifest.json"


def pair(labels):
    return SimpleNamespace(spec=SimpleNamespace(table_name="case", split="development"),
        left_headers=["a", "b"], right_headers=["x", "y"], labels=labels)


def test_sparse_predictions_keep_absence_unknowns_and_threshold_zero_distinct():
    case = pair({(0, 0): 1, (0, 1): 0, (1, 1): 1})
    rows = list(prediction_rows([case], {"case": {(0, 0): .8, (1, 0): .6}}, method="native", threshold=None))
    assert rows[-1]["score"] is None and not rows[-1]["returned"] and not rows[-1]["predicted"]
    metrics = summarize(rows)
    assert [metrics[k] for k in ("true_positive", "false_positive", "false_negative", "true_negative")] == [1, 0, 1, 1]
    assert metrics["unknown_pairs"] == metrics["unknown_positive_proposals_requiring_review"] == 1
    assert metrics["f1"]["value"] == pytest.approx(2 / 3)
    assert metrics["returned_list_positive_recall_at_3"]["value"] == .5
    assert metrics["complete_proposal_set_accuracy"]["value"] is None
    empty = list(prediction_rows([case], {"case": {}}, method="native", threshold=0))
    assert not any(r["predicted"] for r in empty)


def test_native_zero_score_and_many_to_one_are_preserved():
    case = pair({(0, 0): 1, (0, 1): 0, (1, 0): 1, (1, 1): 0})
    rows = list(prediction_rows([case], {"case": {(0, 0): 0., (1, 0): .8}}, method="native", threshold=None))
    metrics = summarize(rows)
    assert metrics["true_positive"] == 2 and metrics["f1"]["value"] == 1
    assert metrics["complete_proposal_set_accuracy"]["value"] == 1


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -1, 1.1])
def test_invalid_scores_fail(value):
    with pytest.raises(ValueError):
        list(prediction_rows([pair({})], {"case": {(0, 0): value}}, method="native", threshold=None))


def test_window_is_applied_before_profiling_and_keeps_labels(corpus):
    manifest, _, entries = load_wdc(corpus)
    sampled, inventory = sampled_entries(manifest, entries, "development", [], 1)
    case = next(c for c in manifest.cases if c.split == "development")
    assert parse_table(sampled[case.source.path])[1] == parse_table(entries[case.source.path])[1][:1]
    assert all(sampled[p] == v for p, v in entries.items() if "correspondences" in p)
    assert all(v["rows"] == 1 and v["original_rows"] == 2 for v in inventory.values())
    assert sampled != entries
    assert sum(c.records for c in collect_pairs(manifest, sampled, "development")) == 2
    assert inventory == sampled_entries(manifest, entries, "development", [], 1)[1]


@pytest.mark.parametrize("headers", [["same", "same"], ["", "other"]])
def test_ambiguous_raw_headers_rejected(corpus, headers):
    manifest, _, entries = load_wdc(corpus)
    case = next(c for c in manifest.cases if c.split == "development")
    entries[case.source.path] = table(headers, [["1", "2"]])
    with pytest.raises(ValueError, match="unique raw headers"):
        sampled_entries(manifest, entries, "development", [], 1)


@pytest.mark.parametrize("options", [{"split": "test"}, {"sample_rows": True}, {"repeats": 0},
    {"warmups": 6}, {"worker_timeout": 0}, {"external_methods": ["invented"]},
    {"modes": ["cold-process", "cold-process"]}])
def test_invalid_protocol_fails_before_output(tmp_path, options):
    output = tmp_path / "output"
    with pytest.raises(ValueError):
        benchmark_external(tmp_path / "missing.json", output=output, resources=tmp_path / "resources", **options)
    assert not output.exists()


def test_regression_requires_explicit_overlap_exclusion(corpus, tmp_path):
    output = tmp_path / "output"
    with pytest.raises(ValueError, match="overlap"):
        benchmark_external(corpus, output=output, resources=tmp_path / "missing", split="test", test_purpose="regression")
    assert not output.exists()


@pytest.mark.parametrize("change", ["label", "returned", "predicted", "population", "score", "availability"])
def test_repeated_candidate_evidence_must_agree(change):
    rows = list(prediction_rows([pair({(0, 0): 1})], {"case": {(0, 0): .8}}, method="native", threshold=None))
    changed = deepcopy(rows)
    if change == "population": changed.pop()
    elif change == "score": changed[0]["score"] += .01
    elif change == "availability": changed[0]["score"] = None
    elif change == "label": changed[0]["label"] = 0
    else: changed[0][change] = not changed[0][change]
    with pytest.raises(ValueError):
        check_rows(changed, rows)


def archive(path):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as handle:
        handle.writestr(path, "data")
    return stream.getvalue()


@pytest.mark.parametrize("path", ["../escape", "/escape", "wrong/file", "data/../escape"])
def test_resource_archives_reject_paths_and_bad_checksums(tmp_path, path):
    raw = archive(path)
    with pytest.raises(ValueError):
        extract_resource(raw, tmp_path / "output", "data", "corpora", hashlib.sha256(raw).hexdigest())
    with pytest.raises(ValueError):
        extract_resource(raw, tmp_path / "other", "data", "corpora", "0" * 64)
    assert not (tmp_path / "escape").exists()


def test_explicit_preparation_checks_retained_archives_and_extracted_files(tmp_path, monkeypatch):
    from docify import external_resources as resources
    raw = archive("tiny/file.txt")
    monkeypatch.setattr(resources, "RESOURCES", {"tiny": ("corpora", hashlib.sha256(raw).hexdigest())})
    class Response(io.BytesIO):
        url = "https://raw.githubusercontent.com/nltk/nltk_data/gh-pages/packages/corpora/tiny.zip"
    monkeypatch.setattr(resources.urllib.request, "urlopen", lambda *args, **kwargs: Response(raw))
    output = tmp_path / "resources"
    report = prepare_external_resources(output)
    assert verify_resources(output) == report["sha256"]
    with pytest.raises(ValueError): prepare_external_resources(output)
    (output / "nltk_data/corpora/tiny/file.txt").write_text("changed")
    with pytest.raises(ValueError): verify_resources(output)


def native_resources():
    pytest.importorskip("valentine")
    path = os.environ.get("DOCIFY_TEST_EXTERNAL_RESOURCES")
    if not path:
        pytest.skip("Set DOCIFY_TEST_EXTERNAL_RESOURCES to a prepared resource bundle")
    return Path(path)


@pytest.mark.parametrize("method", list(CONFIGURATIONS))
def test_native_matchers_use_prepared_resources_without_network(corpus, method, monkeypatch):
    resources = native_resources()
    verify_resources(resources)
    manifest, _, entries = load_wdc(corpus)
    entries, _ = sampled_entries(manifest, entries, "development", [], 20)
    cases = collect_pairs(manifest, entries, "development")
    import socket
    def forbidden(*args, **kwargs): raise AssertionError("Unexpected matching-time network access")
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    scores = external_scores(cases, entries, method, resources)
    rows = list(prediction_rows(cases, scores, method=method, threshold=None))
    assert len(rows) == 6 and all(not r["confirmed"] for r in rows)
    assert all(r["score"] is None for r in rows if not r["returned"])
    assert package_identity()["version"] == "1.0.0"


def test_native_suite_repeats_shared_populations_and_preserves_evidence(corpus, tmp_path):
    resources = native_resources()
    pytest.importorskip("sklearn")
    train_wdc(corpus, kind="gradient-boosting", output=tmp_path / "model")
    output = tmp_path / "run"
    report = benchmark_external(corpus, output=output, resources=resources,
        model_paths=[tmp_path / "model/model.json"], repeats=2, warmups=1)
    assert len(report["methods"]) == 5 and report["evaluated"]["labeled_pairs"] == 4
    assert report["cbc_solver"]["probe"] == "integer-optimum-2"
    assert json.loads((output / "plan.json").read_text())["definition"]["cbc_solver"] == report["cbc_solver"]
    for result in report["methods"].values():
        assert result["modes"]["cold-process"]["worker_count"] == 2
        assert result["modes"]["warm-session"]["worker_count"] == 1
        assert len(result["modes"]["warm-session"]["passes"]) == 2
    state = json.loads((output / "run-state.json").read_text())
    assert state["status"] == "complete"
    assert state["summary_sha256"] == hashlib.sha256((output / "summary.json").read_bytes()).hexdigest()
    assert len((output / "candidate-results.jsonl").read_text().splitlines()) == 30
    assert "Time reduction %" in (output / "report.html").read_text()
    assert "default-src 'none'" in (output / "report.html").read_text()
    assert "matching_time_reduction_percent" in (output / "results.csv").read_text()
    with pytest.raises(ValueError): benchmark_external(corpus, output=output, resources=resources)


def test_reports_escape_headers_and_separate_unknown_proposals(tmp_path):
    rows = list(prediction_rows([pair({(0, 0): 0})], {"case": {(0, 0): .8, (1, 0): .7}}, method="method", threshold=None))
    rows[0]["source_header"] = "=UNSAFE()"
    reference = tmp_path / "predictions.json"
    reference.write_text(json.dumps(rows))
    result = {**summarize(rows), "modes": {"cold-process": {"matching_seconds": {"median": 1.},
        "worker_peak_rss_bytes": {"median": 2**20}, "worker_count": 1}}}
    report = {"methods": {"method": result}, "baseline": "method", "evaluated": {"table_pairs": 1, "labeled_pairs": 1},
        "split": "development", "purpose": "<script>", "excluded_pairs": [], "sample_rows": 20, "notes": ["<script>"]}
    publish_reports(tmp_path, report, {"method": reference})
    assert "'=UNSAFE()" in (tmp_path / "errors.csv").read_text()
    assert "<script>" not in (tmp_path / "report.html").read_text()
    assert len((tmp_path / "unknown-proposals.csv").read_text().splitlines()) == 2
