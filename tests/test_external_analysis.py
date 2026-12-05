"""Paired external diagnostics must preserve sparse evidence and partial labels."""
from copy import deepcopy
import csv
import io
import json
import socket

import pytest

from docify import external_analysis as analysis
from docify.benchmark_support import file_sha, write_json
from docify.external_matching import summarize
from docify.matching_model import digest

BASE, METHOD = "valentine-coma-values", "tfidf"


def evidence():
    # Each of the four paired outcomes occurs once per explicit label group.
    labels = [1] * 4 + [0] * 4 + [None] * 4
    base = [True, True, False, False, False, False, True, True, True, True, False, False]
    method = [True, False, True, False, False, True, False, True, True, False, True, False]
    rows, methods, specs = [], {}, []
    for name, decisions, kind, threshold in ((BASE, base, "external", None), (METHOD, method, "docify", .5)):
        own = []
        for i, (label, decision) in enumerate(zip(labels, decisions)):
            returned = decision if kind == "external" else True
            own.append({"table_pair": "case", "split": "development", "method": name,
                "source_index": i // 3, "source_header": "<script>unsafe</script>" if i // 3 == 0 else f"source{i // 3}",
                "target_index": i % 3, "target_header": "=FORMULA()" if i % 3 == 0 else f"target{i % 3}",
                "label": label, "score": (0. if i == 1 else .4) if kind == "external" and returned else
                    None if kind == "external" else .9 if decision else .1,
                "returned": returned, "predicted": decision, "confirmed": False})
        methods[name] = {"type": kind, "threshold": threshold, **summarize(own)}
        specs.append({"name": name, "type": kind, "threshold": threshold})
        rows.extend(own)
    plan = {"format": "docify.external-plan", "format_version": 1, "split": "development", "purpose": "development", "methods": specs}
    summary = {"format": "docify.external-benchmark", "format_version": 1, "split": "development", "purpose": "development",
        "methods": methods, "plan_sha256": digest(plan), "evaluated": {"table_pairs": 1, "tables": 2, "labeled_pairs": 8,
        "positive_labels": 4, "negative_labels": 4}}
    return summary, plan, rows


def saved_run(tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    summary, plan, rows = evidence()
    write_json(run / "summary.json", summary)
    write_json(run / "plan.json", {"definition": plan, "sha256": digest(plan)})
    write_json(run / "run-state.json", {"status": "complete", "plan_sha256": digest(plan), "summary_sha256": file_sha(run / "summary.json")})
    (run / "candidate-results.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows))
    return run


def test_paired_errors_preserve_native_zero_scores_unknowns_and_both_directions():
    summary, plan, rows = evidence()
    grouped, population = analysis.audit_external(summary, plan, rows)
    files = analysis.compare_external(grouped, baseline=BASE, method=METHOD, bootstrap_repeats=20)
    report = files["analysis.json"]
    assert population["labeled_pairs"] == 8
    assert all(value == 1 for group in report["outcomes"].values() for value in group.values())
    assert report["metrics"][METHOD]["unknown_pairs"] == 4
    assert report["metrics"][METHOD]["false_positive"] == 2
    assert report["bootstrap"]["differences"][METHOD]["percentile_95"] == [0., 0.]
    for name in ("missed-by-method.csv", "missed-by-baseline.csv", "extra-false-positives.csv", "baseline-false-positives.csv"):
        assert len(list(csv.DictReader(io.StringIO(files[name])))) == 1
    assert len(list(csv.DictReader(io.StringIO(files["shared-errors.csv"])))) == 2
    assert len(list(csv.DictReader(io.StringIO(files["errors.csv"])))) == 6
    unknown = list(csv.DictReader(io.StringIO(files["unknown-disagreements.csv"])))
    assert len(unknown) == 2 and all(row["label"] == "" for row in unknown)
    assert "<script>" not in files["report.html"] and "&lt;script&gt;" in files["report.html"]
    assert "'=FORMULA()" in files["errors.csv"]
    assert "default-src 'none'" in files["report.html"]


@pytest.mark.parametrize("change", ["duplicate", "missing-known", "missing-unknown", "label", "header", "column-header",
    "availability", "native-decision", "docify-decision", "nan", "boolean-score", "confirmed", "boolean-index", "boolean-label", "method", "split"])
def test_audit_rejects_inconsistent_candidate_evidence(change):
    summary, plan, rows = evidence()
    if change == "duplicate": rows.append(deepcopy(rows[0]))
    elif change == "missing-known": rows.pop(0)
    elif change == "missing-unknown": rows.pop(8)
    elif change == "label": rows[0]["label"] = 0
    elif change == "header": rows[0]["source_header"] = "different"
    elif change == "column-header":
        for i in (0, 12): rows[i]["source_header"] = "different"
    elif change == "availability": rows[0]["score"] = None
    elif change == "native-decision": rows[0]["predicted"] = False
    elif change == "docify-decision": rows[12]["predicted"] = False
    elif change == "nan": rows[0]["score"] = float("nan")
    elif change == "boolean-score": rows[0]["score"] = True
    elif change == "confirmed": rows[0]["confirmed"] = True
    elif change == "boolean-index": rows[0]["source_index"] = False
    elif change == "boolean-label": rows[0]["label"] = True
    elif change == "method": rows[0]["method"] = "unknown"
    elif change == "split": rows[0]["split"] = "test"
    with pytest.raises(ValueError): analysis.audit_external(summary, plan, rows)


@pytest.mark.parametrize("change", ["count", "ratio-denominator", "unknown-count", "population", "threshold", "native-threshold", "inventory", "incomplete-matrix"])
def test_audit_rejects_invalid_summaries_or_protocols(change):
    summary, plan, rows = evidence()
    if change == "count": summary["methods"][METHOD]["false_positive"] += 1
    elif change == "ratio-denominator": summary["methods"][METHOD]["f1"]["denominator"] += 1
    elif change == "unknown-count": summary["methods"][METHOD]["unknown_pairs"] -= 1
    elif change == "population": summary["evaluated"]["positive_labels"] += 1
    elif change == "threshold": plan["methods"][1]["threshold"] = .7
    elif change == "native-threshold":
        plan["methods"][0]["threshold"] = summary["methods"][BASE]["threshold"] = 0.
    elif change == "inventory": plan["methods"][1]["name"] = BASE
    elif change == "incomplete-matrix": rows = [row for i, row in enumerate(rows) if i not in (11, 23)]
    with pytest.raises(ValueError): analysis.audit_external(summary, plan, rows)


def test_analysis_is_read_only_and_needs_no_rescoring_or_network(tmp_path, monkeypatch):
    from docify import external_matching
    run = saved_run(tmp_path)
    before = {path.name: path.read_bytes() for path in run.iterdir()}
    def forbidden(*args, **kwargs): raise AssertionError("Unexpected rescoring or network access")
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(external_matching, "external_scores", forbidden)
    report = analysis.analyze_external(run, output=tmp_path / "analysis", bootstrap_repeats=20)
    assert report["source_sha256"] == {path.name: file_sha(path) for path in run.iterdir()}
    assert {path.name: path.read_bytes() for path in run.iterdir()} == before
    assert (tmp_path / "analysis/report.html").is_file()
    with pytest.raises(ValueError, match="never overwritten"):
        analysis.analyze_external(run, output=tmp_path / "analysis")


@pytest.mark.parametrize("change", ["failed", "summary-hash", "plan-hash", "plan-identity"])
def test_analysis_requires_complete_checksum_consistent_run(tmp_path, change):
    run = saved_run(tmp_path)
    state = json.loads((run / "run-state.json").read_text())
    if change == "failed": state["status"] = "failed"
    elif change == "summary-hash": state["summary_sha256"] = "0" * 64
    elif change == "plan-identity": state["plan_sha256"] = "0" * 64
    else:
        payload = json.loads((run / "plan.json").read_text())
        payload["definition"]["purpose"] = "changed"
        write_json(run / "plan.json", payload)
    write_json(run / "run-state.json", state)
    with pytest.raises(ValueError, match="checksum-consistent"):
        analysis.analyze_external(run, output=tmp_path / "analysis")
    assert not (tmp_path / "analysis").exists()


def test_regression_rejected_before_reading_predictions(tmp_path, monkeypatch):
    run = tmp_path / "regression"
    run.mkdir()
    summary, _, _ = evidence()
    summary.update(split="test", purpose="previously-inspected-regression")
    write_json(run / "summary.json", summary)
    def forbidden(*args, **kwargs): raise AssertionError("Test predictions must not be opened")
    monkeypatch.setattr(analysis, "load_external_predictions", forbidden)
    with pytest.raises(ValueError, match="development runs only"):
        analysis.analyze_external(run, output=tmp_path / "analysis")


def test_changed_evidence_during_analysis_is_rejected(tmp_path, monkeypatch):
    run = saved_run(tmp_path)
    original = analysis.compare_external
    def changed(*args, **kwargs):
        result = original(*args, **kwargs)
        with (run / "candidate-results.jsonl").open("a") as handle: handle.write("\n")
        return result
    monkeypatch.setattr(analysis, "compare_external", changed)
    with pytest.raises(ValueError, match="changed during analysis"):
        analysis.analyze_external(run, output=tmp_path / "analysis", bootstrap_repeats=20)
    assert not (tmp_path / "analysis").exists()


def test_cli_analyzes_completed_run_and_reports_counts(tmp_path, monkeypatch, capsys):
    from docify.cli import main
    run = saved_run(tmp_path)
    monkeypatch.setattr("sys.argv", ["docify", "analyze-external", "--run", str(run), "--output", str(tmp_path / "analysis"), "--bootstrap-repeats", "20"])
    main()
    report = json.loads(capsys.readouterr().out)
    assert report["baseline"] == BASE and report["method"] == METHOD
    assert report["outcomes"]["positive"]["baseline_only_correct"] == 1


def test_prediction_line_budget_is_enforced(tmp_path):
    path = tmp_path / "too-large.jsonl"
    path.write_bytes(b" " * (64 * 1024 + 1))
    with pytest.raises(ValueError, match="byte/row budgets"):
        analysis.load_external_predictions(path)
