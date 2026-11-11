"""Offline, labeled evaluation. This module never imports a database adapter."""
from __future__ import annotations

import hashlib
import importlib.metadata
import json
import math
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import time
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from . import __version__
from .engine import build_preview, extended
from .inference import METHODS, profile_dataset, rank_candidates, suggest_mappings
from .models import DataType, ReviewPlan, TargetSchema
from .parsers import MAX_BYTES, MAX_RECORDS, parse_file


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Artifact(StrictModel):
    path: str = Field(min_length=1, max_length=512)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class Case(StrictModel):
    id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    source_group: str = Field(min_length=1, max_length=128)
    domain: str = Field(min_length=1, max_length=128)
    split: Literal["smoke", "train", "development", "test"]
    data_kind: Literal["synthetic", "real"]
    provenance: str = Field(min_length=1, max_length=2000)
    sampling_seed: int | None = Field(default=None, ge=0, le=2**32 - 1)
    source: Artifact
    schema_file: Artifact
    labels: Artifact


class Manifest(StrictModel):
    format: Literal["docify.evaluation"]
    format_version: Literal[1]
    name: str = Field(min_length=1, max_length=128)
    cases: list[Case] = Field(min_length=1, max_length=100)

    @field_validator("format_version", mode="before")
    @classmethod
    def integer_version(cls, value):
        if type(value) is not int:
            raise ValueError("format_version must be an integer")
        return value

    @model_validator(mode="after")
    def split_integrity(self):
        if len({case.id for case in self.cases}) != len(self.cases):
            raise ValueError("Case IDs must be unique")
        groups, hashes = {}, {}
        for case in self.cases:
            for registry, key in ((groups, case.source_group), (hashes, case.source.sha256)):
                if key in registry and registry[key] != case.split:
                    raise ValueError("A source group or identical source bytes cannot cross splits")
                registry[key] = case.split
        return self


class FieldLabel(StrictModel):
    source: str
    target: str | None
    inferred_type: DataType | None = None


class IssueLabel(StrictModel):
    field: str
    code: str


class RowLabel(StrictModel):
    row: int = Field(ge=1, le=MAX_RECORDS)
    outcome: Literal["accepted", "rejected", "duplicate"]
    document: dict | None = None
    errors: list[IssueLabel] | None = None

    @model_validator(mode="after")
    def outcome_details(self):
        if (self.document is not None) != (self.outcome == "accepted"):
            raise ValueError("Only accepted row labels require a complete business document")
        if self.outcome == "rejected":
            if not self.errors:
                raise ValueError("Rejected row labels require expected field/code errors")
        elif self.errors is not None:
            raise ValueError("Only rejected row labels can have errors")
        return self


class Labels(StrictModel):
    fields: list[FieldLabel] = Field(min_length=1, max_length=500)
    rows: list[RowLabel] = Field(min_length=1, max_length=MAX_RECORDS)


def strict_json(raw: bytes):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError(f"Duplicate JSON property: {key}")
            result[key] = value
        return result

    def constant(_):
        raise ValueError("Nonfinite JSON values are not supported")

    try:
        value = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=pairs, parse_constant=constant)
    except RecursionError as error:
        raise ValueError("Evaluation JSON is too deeply nested") from error

    def check(item, depth=0):
        if depth > 40:
            raise ValueError("Evaluation JSON is too deeply nested")
        if isinstance(item, float) and not math.isfinite(item):
            raise ValueError("Nonfinite JSON values are not supported")
        for child in item.values() if isinstance(item, dict) else item if isinstance(item, list) else []:
            check(child, depth + 1)
    check(value)
    return value


def artifact_bytes(root: Path, artifact: Artifact, limit: int) -> bytes:
    relative = Path(artifact.path)
    resolved = (root / relative).resolve()
    if relative.is_absolute() or ".." in relative.parts or not resolved.is_relative_to(root.resolve()):
        raise ValueError("Evaluation files must stay inside the manifest directory")
    with resolved.open("rb") as handle:
        raw = handle.read(limit + 1)
    if len(raw) > limit:
        raise ValueError(f"Evaluation file exceeds {limit} bytes: {artifact.path}")
    if hashlib.sha256(raw).hexdigest() != artifact.sha256:
        raise ValueError(f"SHA-256 mismatch: {artifact.path}; review changed data before updating the manifest")
    return raw


def load_manifest(path: Path, *, verify_artifacts=True):
    with path.open("rb") as handle:
        raw = handle.read(2 * 1024 * 1024 + 1)
    if len(raw) > 2 * 1024 * 1024:
        raise ValueError("Evaluation manifest exceeds 2 MiB")
    manifest = Manifest.model_validate(strict_json(raw))
    # Verify all splits' identities before running any selected case.
    if verify_artifacts:
        for case in manifest.cases:
            artifact_bytes(path.parent, case.source, MAX_BYTES)
            artifact_bytes(path.parent, case.schema_file, 2 * 1024 * 1024)
            artifact_bytes(path.parent, case.labels, 20 * 1024 * 1024)
    return manifest, hashlib.sha256(raw).hexdigest()


def ratio(numerator: int, denominator: int) -> dict:
    return {"numerator": numerator, "denominator": denominator,
            "value": numerator / denominator if denominator else None}


def mapping_metrics(rows: list[dict]) -> dict:
    mapped = [row for row in rows if row["expected_target"] is not None]
    unmapped = [row for row in rows if row["expected_target"] is None]
    confident = [row for row in rows if row["predicted_target"] is not None and not row["review_required"]]
    typed = [row for row in rows if row["expected_type"] is not None]
    correct = lambda group: sum(row["expected_target"] == row["predicted_target"] for row in group)
    return {"mapping_accuracy": ratio(correct(rows), len(rows)),
            "mapped_accuracy": ratio(correct(mapped), len(mapped)),
            "unmapped_accuracy": ratio(correct(unmapped), len(unmapped)),
            "high_confidence_precision": ratio(correct(confident), len(confident)),
            "high_confidence_coverage": ratio(len(confident), len(rows)),
            "type_inference_accuracy": ratio(sum(row["inferred_type"] == row["expected_type"] for row in typed), len(typed)),
            "suggestions_requiring_review": sum(row["review_required"] for row in rows),
            "mapping_corrections_needed": len(rows) - correct(rows)}


def mismatch_paths(actual, expected, path="") -> list[str]:
    """Compare types and complete values, without copying values to the report."""
    if type(actual) is not type(expected):
        return [path or "/"]
    if isinstance(actual, dict):
        paths = []
        for key in sorted(actual.keys() | expected.keys()):
            child = path + "/" + key.replace("~", "~0").replace("/", "~1")
            paths.extend([child] if key not in actual or key not in expected else mismatch_paths(actual[key], expected[key], child))
        return paths
    if isinstance(actual, list):
        if len(actual) != len(expected):
            return [path or "/"]
        return [p for i, (a, b) in enumerate(zip(actual, expected)) for p in mismatch_paths(a, b, f"{path}/{i}")]
    return [] if actual == expected else [path or "/"]


def peak_rss():
    try:
        import resource
        value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return int(value if sys.platform == "darwin" else value * 1024)
    except (ImportError, AttributeError):
        return None


def evaluate_case(root: Path, case: Case) -> dict:
    source = artifact_bytes(root, case.source, MAX_BYTES)
    schema = TargetSchema.model_validate(strict_json(artifact_bytes(root, case.schema_file, 2 * 1024 * 1024)))
    labels = Labels.model_validate(strict_json(artifact_bytes(root, case.labels, 20 * 1024 * 1024)))
    start = time.perf_counter()
    dataset = parse_file(case.source.path, source, "source_1")
    parsed = time.perf_counter()
    profile = profile_dataset(dataset)
    profiled = time.perf_counter()
    by_field = {label.source: label for label in labels.fields}
    if len(by_field) != len(labels.fields) or set(by_field) != set(dataset.fields):
        raise ValueError(f"{case.id}: label every parsed field exactly once, including explicit skips")
    if {label.row for label in labels.rows} != set(range(1, len(dataset.records) + 1)) or len(labels.rows) != len(dataset.records):
        raise ValueError(f"{case.id}: label every parsed row exactly once, using one-based parsed order")
    if len(dataset.fields) * len(schema.fields) > 25_000:
        raise ValueError("Evaluation is limited to 25,000 candidate field pairs per case")
    plan = ReviewPlan.model_validate({"schema": schema.model_dump(), "reviewed": True,
        "mappings": [{"dataset_id": dataset.id, "source": label.source, "target": label.target, "confirmed": True} for label in labels.fields]})
    field_results, candidates, method_seconds = [], [], {}
    for method in METHODS:
        before = time.perf_counter()
        suggestions = suggest_mappings([profile], schema, method=method)
        method_seconds[method] = time.perf_counter() - before
        for suggestion, field in zip(suggestions, profile["fields"]):
            label = by_field[suggestion["source"]]
            field_results.append({"case_id": case.id, "source_group": case.source_group, "domain": case.domain,
                "split": case.split, "method": method, "source_field": label.source,
                "expected_target": label.target, "predicted_target": suggestion["target"],
                "score": suggestion["score"], "review_required": suggestion["review_required"],
                "expected_type": label.inferred_type, "inferred_type": field["inferred_type"]})
            if method == "hybrid":
                for candidate in rank_candidates(field, schema):
                    candidates.append({"case_id": case.id, "source_group": case.source_group, "domain": case.domain,
                        "split": case.split, "source_sha256": case.source.sha256, "source_field": label.source,
                        "expected_target": label.target, "candidate_target": candidate["target"],
                        "label": int(candidate["target"] == label.target),
                        "features": {key: candidate[key] for key in ("name_similarity", "token_overlap", "type_compatibility", "value_pattern")}})
    conversion_start = time.perf_counter()
    preview = build_preview([dataset], plan)
    conversion_seconds = time.perf_counter() - conversion_start
    actual = {}
    for category, outcome in (("accepted", "accepted"), ("rejected", "rejected"), ("duplicates", "duplicate")):
        for entry in preview[category]:
            actual[entry["source"]["location"]] = (outcome, entry)
    row_results = []
    for label in sorted(labels.rows, key=lambda row: row.row):
        location = dataset.records[label.row - 1].location
        outcome, entry = actual[location]
        paths = mismatch_paths(extended(entry["document"]), label.document) if outcome == label.outcome == "accepted" else []
        errors = sorted({(issue["field"], issue["code"]) for issue in entry.get("errors", [])})
        expected_errors = sorted({(issue.field, issue.code) for issue in label.errors or []})
        correct = outcome == label.outcome and not paths and errors == expected_errors
        row_results.append({"case_id": case.id, "row": label.row, "location": location,
            "expected_outcome": label.outcome, "actual_outcome": outcome, "correct": correct,
            "mismatch_paths": paths, "expected_errors": expected_errors, "actual_errors": errors,
            "incorrect_accepted_document": outcome == label.outcome == "accepted" and bool(paths),
            "unsafe_acceptance": outcome == "accepted" and label.outcome != "accepted"})
    end = time.perf_counter()
    pipeline_seconds = parsed - start + profiled - parsed + sum(method_seconds.values()) + conversion_seconds
    return {"case": {"id": case.id, "source_group": case.source_group, "domain": case.domain,
                "split": case.split, "data_kind": case.data_kind, "provenance": case.provenance, "sampling_seed": case.sampling_seed,
                "artifacts": {key: getattr(case, key).model_dump() for key in ("source", "schema_file", "labels")},
                "records": len(dataset.records), "fields": len(dataset.fields), "preview_counts": preview["summary"],
                "timing": {"parse_seconds": parsed - start, "profile_seconds": profiled - parsed,
                    "mapping_seconds": method_seconds, "oracle_conversion_seconds": conversion_seconds,
                    "pipeline_seconds": pipeline_seconds, "worker_evaluation_seconds": end - start,
                    "records_per_second": len(dataset.records) / pipeline_seconds},
                "peak_process_rss_bytes": peak_rss()},
            "field_results": field_results, "row_results": row_results, "candidates": candidates}


def conversion_metrics(rows):
    incorrect = sum(row["incorrect_accepted_document"] for row in rows)
    unsafe = sum(row["unsafe_acceptance"] for row in rows)
    return {"row_accuracy": ratio(sum(row["correct"] for row in rows), len(rows)),
            "incorrect_accepted_documents": incorrect, "unsafe_acceptances": unsafe,
            "silent_conversion_errors": incorrect + unsafe,
            "unexpected_rejections": sum(row["actual_outcome"] == "rejected" and row["expected_outcome"] == "accepted" for row in rows),
            "row_mismatches": sum(not row["correct"] for row in rows)}


def write_json(path: Path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2) + "\n", encoding="utf-8")


def markdown_report(report: dict) -> str:
    def metric(value):
        fraction = f"{value['numerator']}/{value['denominator']}"
        return fraction + (f" ({value['value']:.1%})" if value["value"] is not None else " (n/a)")
    lines = ["# Docify evaluation", "", f"Version {report['docify_version']}; split `{report['split']}`; {len(report['cases'])} cases.", "",
        "Offline flat-file evaluation. Conversion uses labeled oracle mappings. No MongoDB operations.", "",
        "| Method | Mapping accuracy | High-confidence precision | High-confidence coverage | Corrections needed |",
        "| --- | --- | --- | --- | --- |"]
    for method, data in report["mapping"].items():
        lines.append(f"| {method} | {metric(data['mapping_accuracy'])} | {metric(data['high_confidence_precision'])} | {metric(data['high_confidence_coverage'])} | {data['mapping_corrections_needed']} |")
    result = report["conversion"]
    lines.extend(["", f"Conversion row accuracy: **{metric(result['row_accuracy'])}**. Silent conversion errors: **{result['silent_conversion_errors']}**. Total row mismatches: **{result['row_mismatches']}**.", "",
        "| Case | Data kind | Records | Pipeline seconds | Records/second | Worker peak RSS bytes |",
        "| --- | --- | --- | --- | --- | --- |"])
    for case in report["cases"]:
        timing = case["timing"]
        lines.append(f"| {case['id']} | {case['data_kind']} | {case['records']} | {timing['pipeline_seconds']:.6f} | {timing['records_per_second']:.1f} | {case['peak_process_rss_bytes'] if case['peak_process_rss_bytes'] is not None else 'unavailable'} |")
    lines.extend(["", "Pipeline timing covers parsing, profiling, four mapping methods and oracle conversion. Peak RSS covers the fresh worker's lifetime, including imports and labels; it is not incremental allocation. See summary.json for full definitions, denominators, hashes and environment.", "",
        "Synthetic smoke results verify the runner and do not establish real-data accuracy or representative throughput. Candidate examples contain labels and field/schema names; keep private datasets and reports local. Keep related sources grouped and final test sources separate from tuning and training.", ""])
    return "\n".join(lines)


def run_evaluation(manifest_path: Path, *, split: str, output: Path, timeout: int = 120) -> dict:
    manifest_path, output = manifest_path.resolve(), output.absolute()
    manifest, manifest_sha = load_manifest(manifest_path)
    selected = [case for case in manifest.cases if case.split == split]
    if not selected:
        raise ValueError(f"No cases belong to split {split}")
    if output.exists():
        raise ValueError("Choose a new output directory; previous evaluation results are never overwritten")
    output.parent.mkdir(parents=True, exist_ok=True)
    cases, fields, rows, candidate_count = [], [], [], 0
    start = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix=".docify-evaluation-", dir=output.parent) as staging:
        stage = Path(staging)
        with (stage / "candidate-examples.jsonl").open("w", encoding="utf-8") as training:
            for case in selected:
                result = subprocess.run([sys.executable, "-m", "docify.evaluation", str(manifest_path), case.id],
                    capture_output=True, text=True, encoding="utf-8", timeout=timeout)
                if result.returncode:
                    raise ValueError(f"Evaluation case {case.id} failed: {result.stderr.strip()[:3000]}")
                data = json.loads(result.stdout)
                if sum(item["records"] for item in cases) + data["case"]["records"] > 100_000:
                    raise ValueError("Evaluation run exceeds 100,000 total records; use separate runs")
                if sum(item["fields"] for item in cases) + data["case"]["fields"] > 10_000:
                    raise ValueError("Evaluation run exceeds 10,000 total fields; use separate runs")
                cases.append(data["case"])
                fields.extend(data["field_results"])
                rows.extend(data["row_results"])
                for item in data["candidates"]:
                    training.write(json.dumps(item, ensure_ascii=False, allow_nan=False) + "\n")
                    candidate_count += 1
        summary = {"format": "docify.evaluation-report", "format_version": 1,
            "docify_version": __version__, "manifest_name": manifest.name, "manifest_sha256": manifest_sha,
            "split": split, "scope": "Offline flat-file evaluation; conversion uses labeled oracle mappings, not model predictions. No MongoDB operations.",
            "environment": {"python": platform.python_version(), "platform": platform.platform(),
                "dependencies": {name: importlib.metadata.version(name) for name in ("pydantic", "pymongo", "openpyxl")}},
            "implementation_sha256": {name: hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()
                for name in ("evaluation.py", "inference.py", "engine.py", "parsers.py", "models.py")},
            "protocol": {"mapping_methods": list(METHODS), "minimum_suggestion_score": 0.55,
                "review_score": 0.86, "review_margin": 0.12, "minimum_type_compatibility": 0.7,
                "hybrid_weights": {"name": 0.6, "tokens": 0.15, "type": 0.15, "pattern": 0.1},
                "exact_alias_override": "0.8 + 0.1 * type + 0.1 * pattern",
                "memory": "Fresh worker lifetime peak RSS includes interpreter/imports, labels, all four methods, conversion and report construction; null when unsupported.",
                "throughput": "Parse + profile + four mapping methods + oracle conversion; excludes worker startup, label validation and report serialization.",
                "split_integrity": "Groups and byte-identical sources may not cross splits. Related/derived sources must be assigned the same group by the curator."},
            "cases": cases, "mapping": {method: mapping_metrics([row for row in fields if row["method"] == method]) for method in METHODS},
            "conversion": conversion_metrics(rows), "candidate_examples": candidate_count,
            "wall_seconds": time.perf_counter() - start}
        write_json(stage / "summary.json", summary)
        (stage / "report.md").write_text(markdown_report(summary), encoding="utf-8")
        for filename, items in (("field-results.jsonl", fields), ("row-results.jsonl", rows)):
            (stage / filename).write_text("".join(json.dumps(item, ensure_ascii=False, allow_nan=False) + "\n" for item in items), encoding="utf-8")
        # Recheck pinned bytes before publishing this run; changed inputs invalidate it.
        _, final_sha = load_manifest(manifest_path)
        if final_sha != manifest_sha:
            raise ValueError("Manifest changed during evaluation")
        output.mkdir(mode=0o700)  # Exclusive creation also protects against another run choosing this name.
        for path in stage.iterdir():
            os.replace(path, output / path.name)
    return summary


if __name__ == "__main__":
    try:
        manifest_path = Path(sys.argv[1])
        manifest, _ = load_manifest(manifest_path, verify_artifacts=False)
        case = next(case for case in manifest.cases if case.id == sys.argv[2])
        print(json.dumps(evaluate_case(manifest_path.parent, case), ensure_ascii=False, allow_nan=False))
    except (ValueError, OSError, RecursionError, StopIteration) as error:
        print(f"Docify evaluation: {error}", file=sys.stderr)
        sys.exit(2)
