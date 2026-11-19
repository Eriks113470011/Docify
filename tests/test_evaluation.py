from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from docify.evaluation import (Artifact, Case, Labels, Manifest, artifact_bytes, conversion_metrics,
    evaluate_case, load_manifest, mapping_metrics, mismatch_paths, run_evaluation, strict_json)
from docify.inference import profile_dataset, rank_candidates, suggest_mappings
from docify.models import TargetSchema
from docify.parsers import parse_file

SMOKE = Path(__file__).resolve().parents[1] / "evaluation" / "smoke"


def copy_corpus(tmp_path):
    root = tmp_path / "corpus"
    shutil.copytree(SMOKE, root)
    return root


def repin(root, manifest):
    for case in manifest["cases"]:
        for key in ("source", "schema_file", "labels"):
            item = case[key]
            item["sha256"] = hashlib.sha256((root / item["path"]).read_bytes()).hexdigest()
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def test_smoke_corpus_complete_and_database_free(monkeypatch):
    import pymongo
    monkeypatch.setattr(pymongo, "MongoClient", lambda *a, **kw: pytest.fail("Evaluation tried MongoDB"))
    manifest, _ = load_manifest(SMOKE / "manifest.json")
    results = [evaluate_case(SMOKE, case) for case in manifest.cases]
    rows = [row for result in results for row in result["row_results"]]
    assert len(rows) == 16
    assert conversion_metrics(rows)["row_accuracy"] == {"numerator": 16, "denominator": 16, "value": 1.0}
    assert {row["actual_outcome"] for row in rows} == {"accepted", "rejected", "duplicate"}
    assert sum(len(result["field_results"]) for result in results) == 18 * 4
    assert all(result["case"]["timing"]["pipeline_seconds"] > 0 for result in results)
    text = json.dumps(results)
    for private in ("private-order-note", "private-device-note", "private-staff-note"):
        assert private not in text
    for result in results:
        for field in {row["source_field"] for row in result["candidates"]}:
            group = [row for row in result["candidates"] if row["source_field"] == field]
            assert sum(row["label"] for row in group) == (group[0]["expected_target"] is not None)


def test_run_subprocess_reports_reproducible_content_and_no_overwrite(tmp_path):
    output = tmp_path / "run-1"
    report = run_evaluation(SMOKE / "manifest.json", split="smoke", output=output)
    from docify import __version__
    assert report["docify_version"] == __version__
    assert report["mapping"]["exact"]["mapping_accuracy"]["numerator"] == 6
    assert report["mapping"]["hybrid"]["mapping_accuracy"]["denominator"] == 18
    assert report["conversion"]["silent_conversion_errors"] == 0
    assert set(path.name for path in output.iterdir()) == {"report.md", "summary.json", "field-results.jsonl", "row-results.jsonl", "candidate-examples.jsonl"}
    assert "16/16" in (output / "report.md").read_text()
    assert len(report["implementation_sha256"]) == 5
    again = tmp_path / "run-2"
    run_evaluation(SMOKE / "manifest.json", split="smoke", output=again)
    for name in ("field-results.jsonl", "row-results.jsonl", "candidate-examples.jsonl"):
        assert (output / name).read_bytes() == (again / name).read_bytes()
    before = (output / "summary.json").read_bytes()
    with pytest.raises(ValueError, match="never overwritten"):
        run_evaluation(SMOKE / "manifest.json", split="smoke", output=output)
    assert (output / "summary.json").read_bytes() == before


@pytest.mark.parametrize("identity", ["source_group", "hash"])
def test_split_leakage_rejected(identity):
    raw = json.loads((SMOKE / "manifest.json").read_text())
    a, b = raw["cases"][:2]
    b["split"] = "test"
    if identity == "source_group":
        b["source_group"] = a["source_group"]
    else:
        b["source"]["sha256"] = a["source"]["sha256"]
    with pytest.raises(ValueError, match="cannot cross splits"):
        Manifest.model_validate(raw)


@pytest.mark.parametrize("version", [True, "1", 1.0, 2])
def test_manifest_version_is_strict(version):
    raw = json.loads((SMOKE / "manifest.json").read_text())
    raw["format_version"] = version
    with pytest.raises(ValueError):
        Manifest.model_validate(raw)


@pytest.mark.parametrize("key", ["source", "schema_file", "labels"])
def test_changed_artifacts_do_not_publish(tmp_path, key):
    root = copy_corpus(tmp_path)
    manifest = json.loads((root / "manifest.json").read_text())
    path = root / manifest["cases"][0][key]["path"]
    path.write_bytes(path.read_bytes() + b"\n")
    output = tmp_path / "results"
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        run_evaluation(root / "manifest.json", split="smoke", output=output)
    assert not output.exists()


@pytest.mark.parametrize("kind", ["missing_field", "extra_field", "duplicate_field", "missing_row", "duplicate_row", "unknown_target"])
def test_incomplete_or_ambiguous_ground_truth_rejected(tmp_path, kind):
    root = copy_corpus(tmp_path)
    manifest, _ = load_manifest(root / "manifest.json")
    case = manifest.cases[0]
    path = root / case.labels.path
    labels = json.loads(path.read_text())
    if kind == "missing_field":
        labels["fields"].pop()
    elif kind == "extra_field":
        labels["fields"].append({"source": "unknown", "target": None})
    elif kind == "duplicate_field":
        labels["fields"].append(deepcopy(labels["fields"][0]))
    elif kind == "missing_row":
        labels["rows"].pop()
    elif kind == "duplicate_row":
        labels["rows"].append(deepcopy(labels["rows"][0]))
    else:
        labels["fields"][0]["target"] = "unknown"
    path.write_text(json.dumps(labels))
    raw = json.loads((root / "manifest.json").read_text()); repin(root, raw)
    manifest, _ = load_manifest(root / "manifest.json")
    with pytest.raises(ValueError):
        evaluate_case(root, manifest.cases[0])


def test_strict_comparison_catches_types_missing_extra_arrays_and_date_values():
    assert mismatch_paths({"x": True}, {"x": 1}) == ["/x"]
    assert mismatch_paths({"x": 1}, {"x": 1.0}) == ["/x"]
    assert mismatch_paths({"a/b": {"~": ["001"]}, "extra": None}, {"a/b": {"~": ["1"]}, "missing": None}) == ["/a~1b/~0/0", "/extra", "/missing"]
    assert mismatch_paths({"$date": "2026-01-01T00:00:00.000Z"}, {"$date": "2026-01-02T00:00:00.000Z"}) == ["/$date"]
    assert mismatch_paths([1], [1, 2]) == ["/"]
    assert mismatch_paths({"x": [1, 2]}, {"x": [2, 1]}) == ["/x/0", "/x/1"]


def test_wrong_oracle_expectations_are_reported_not_repaired(tmp_path):
    root = copy_corpus(tmp_path)
    manifest = json.loads((root / "manifest.json").read_text())
    labels_path = root / "orders-labels.json"
    labels = json.loads(labels_path.read_text())
    labels["rows"][0]["document"]["quantity"] = 9
    labels["rows"][1] = {"row": 2, "outcome": "rejected", "errors": [{"field": "total", "code": "conversion"}]}
    labels_path.write_text(json.dumps(labels)); repin(root, manifest)
    output = tmp_path / "report"
    result = subprocess.run([sys.executable, "-m", "docify.cli", "evaluate", "--manifest", str(root / "manifest.json"), "--split", "smoke", "--output", str(output)], capture_output=True, text=True)
    assert result.returncode == 1
    report = json.loads((output / "summary.json").read_text())
    assert report["conversion"]["incorrect_accepted_documents"] == 1
    assert report["conversion"]["unsafe_acceptances"] == 1
    assert report["conversion"]["silent_conversion_errors"] == 2
    rows = [json.loads(line) for line in (output / "row-results.jsonl").read_text().splitlines()]
    assert rows[0]["mismatch_paths"] == ["/quantity"]


def test_metrics_keep_zero_denominators_and_wrong_confident_suggestions():
    assert mapping_metrics([])["mapping_accuracy"] == {"numerator": 0, "denominator": 0, "value": None}
    rows = [{"expected_target": None, "predicted_target": "wrong", "review_required": False, "expected_type": None, "inferred_type": "string"},
            {"expected_target": "id", "predicted_target": "id", "review_required": True, "expected_type": "string", "inferred_type": "integer"}]
    result = mapping_metrics(rows)
    assert result["mapping_accuracy"]["numerator"] == 1
    assert result["high_confidence_precision"] == {"numerator": 0, "denominator": 1, "value": 0.0}
    assert result["type_inference_accuracy"] == {"numerator": 0, "denominator": 1, "value": 0.0}
    assert result["mapping_corrections_needed"] == 1


@pytest.mark.parametrize("text", ['{"a":1,"a":2}', '{"a":NaN}', '{"a":1e999}', '[' * 50 + '0' + ']' * 50])
def test_strict_json_rejects_lossy_or_unbounded_labels(text):
    with pytest.raises(ValueError):
        strict_json(text.encode())


def test_paths_and_symlink_escape_and_size_limit(tmp_path):
    outside = tmp_path / "outside.json"; outside.write_bytes(b"{}")
    root = tmp_path / "corpus"; root.mkdir()
    (root / "escape.json").symlink_to(outside)
    for name in ("../outside.json", str(outside), "escape.json"):
        artifact = Artifact(path=name, sha256=hashlib.sha256(b"{}").hexdigest())
        with pytest.raises(ValueError, match="inside"):
            artifact_bytes(root, artifact, 10)
    (root / "big.json").write_bytes(b"123")
    with pytest.raises(ValueError, match="exceeds"):
        artifact_bytes(root, Artifact(path="big.json", sha256="0" * 64), 2)


@pytest.mark.parametrize("extension", ["csv", "tsv", "json", "jsonl", "xlsx"])
def test_real_parsers_are_used_for_each_evaluation_format(tmp_path, extension):
    if extension in {"csv", "tsv"}:
        separator = "," if extension == "csv" else "\t"
        source = f"id{separator}qty\n001{separator}2\n002{separator}bad\n".encode()
    elif extension in {"json", "jsonl"}:
        records = [{"id": "001", "qty": "2"}, {"id": "002", "qty": "bad"}]
        source = (json.dumps(records) if extension == "json" else "\n".join(json.dumps(row) for row in records)).encode()
    else:
        from openpyxl import Workbook
        workbook = Workbook(); sheet = workbook.active
        sheet.append(["id", "qty"]); sheet.append(["001", "2"]); sheet.append(["002", "bad"])
        stream = io.BytesIO(); workbook.save(stream); workbook.close(); source = stream.getvalue()
    schema = {"record_key": "id", "fields": [{"name": "id", "type": "string", "required": True, "nullable": False}, {"name": "quantity", "type": "integer", "required": True, "nullable": False}]}
    labels = {"fields": [{"source": "id", "target": "id", "inferred_type": "string"}, {"source": "qty", "target": "quantity", "inferred_type": "integer"}],
              "rows": [{"row": 1, "outcome": "accepted", "document": {"id": "001", "quantity": 2}}, {"row": 2, "outcome": "rejected", "errors": [{"field": "quantity", "code": "conversion"}]}]}
    def save(name, raw):
        (tmp_path / name).write_bytes(raw)
        return {"path": name, "sha256": hashlib.sha256(raw).hexdigest()}
    case = Case.model_validate({"id": "format", "source_group": "format", "domain": "test", "split": "smoke", "data_kind": "synthetic", "provenance": "Test fixture",
        "source": save("source." + extension, source), "schema_file": save("schema.json", json.dumps(schema).encode()), "labels": save("labels.json", json.dumps(labels).encode())})
    result = evaluate_case(tmp_path, case)
    assert conversion_metrics(result["row_results"])["row_mismatches"] == 0


def test_baselines_ablate_aliases_values_and_preserve_default():
    dataset = parse_file("x.csv", b"sid,gpa,not_related\n001,3.0,foo\n")
    schema = TargetSchema.model_validate({"fields": [{"name": "student_id", "type": "string"}, {"name": "gpa", "type": "number"}]})
    profile = profile_dataset(dataset)
    exact = suggest_mappings([profile], schema, method="exact")
    assert [row["target"] for row in exact] == [None, "gpa", None]
    assert suggest_mappings([profile], schema, method="aliases")[0]["target"] == "student_id"
    assert suggest_mappings([profile], schema) == suggest_mappings([profile], schema, method="hybrid")
    with pytest.raises(ValueError, match="Unknown"):
        rank_candidates(profile["fields"][0], schema, "unknown")


def test_timeout_and_missing_split_do_not_publish(tmp_path, monkeypatch):
    with pytest.raises(ValueError, match="No cases"):
        run_evaluation(SMOKE / "manifest.json", split="test", output=tmp_path / "missing")
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], 1)
    monkeypatch.setattr(subprocess, "run", timeout)
    with pytest.raises(subprocess.TimeoutExpired):
        run_evaluation(SMOKE / "manifest.json", split="smoke", output=tmp_path / "timeout")
    assert not (tmp_path / "timeout").exists()
    assert not list(tmp_path.glob(".docify-evaluation-*"))


def test_inputs_changed_during_run_invalidate_publication(tmp_path, monkeypatch):
    root = copy_corpus(tmp_path)
    real_run = subprocess.run
    changed = False
    def run_and_change(*args, **kwargs):
        nonlocal changed
        result = real_run(*args, **kwargs)
        if not changed:
            path = root / "orders.csv"
            path.write_bytes(path.read_bytes() + b"\n")
            changed = True
        return result
    monkeypatch.setattr(subprocess, "run", run_and_change)
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        run_evaluation(root / "manifest.json", split="smoke", output=tmp_path / "invalidated")
    assert not (tmp_path / "invalidated").exists()
    assert not list(tmp_path.glob(".docify-evaluation-*"))


def test_cli_invalid_labels_exit_two_without_publishing(tmp_path):
    root = copy_corpus(tmp_path)
    manifest = json.loads((root / "manifest.json").read_text())
    path = root / "orders-labels.json"
    labels = json.loads(path.read_text()); labels["rows"].pop()
    path.write_text(json.dumps(labels)); repin(root, manifest)
    output = tmp_path / "invalid"
    result = subprocess.run([sys.executable, "-m", "docify.cli", "evaluate", "--manifest", str(root / "manifest.json"), "--split", "smoke", "--output", str(output)], capture_output=True, text=True)
    assert result.returncode == 2
    assert "label every parsed row" in result.stderr
    assert not output.exists()


@pytest.mark.parametrize("split", ["train", "development", "test"])
def test_selected_split_only_exports_its_cases(tmp_path, split):
    root = copy_corpus(tmp_path)
    manifest = json.loads((root / "manifest.json").read_text())
    manifest["cases"][0]["split"] = split
    repin(root, manifest)
    output = tmp_path / split
    report = run_evaluation(root / "manifest.json", split=split, output=output)
    assert [case["id"] for case in report["cases"]] == ["orders"]
    candidates = [json.loads(line) for line in (output / "candidate-examples.jsonl").read_text().splitlines()]
    assert {row["split"] for row in candidates} == {split}
    assert {row["case_id"] for row in candidates} == {"orders"}
