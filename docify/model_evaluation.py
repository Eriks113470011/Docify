"""Compare a frozen learned matcher with rule controls and offline conversions."""
from __future__ import annotations

import json
from pathlib import Path
import time

from . import __version__
from .engine import build_preview, extended
from .evaluation import conversion_metrics, load_manifest, mismatch_paths, peak_rss, ratio
from .inference import METHODS, suggest_mappings
from .matching_data import collect, ensure_unseen, field_rows, metrics, source_summary
from .matching_model import load_model, predict_mappings
from .models import ReviewPlan
from .training import publish


def score_rows(case, preview, method):
    actual = {}
    for category, outcome in (("accepted", "accepted"), ("rejected", "rejected"), ("duplicates", "duplicate")):
        for entry in preview[category]:
            actual[entry["source"]["location"]] = (outcome, entry)
    rows = []
    for label in sorted(case.labels.rows, key=lambda row: row.row):
        location = case.dataset.records[label.row - 1].location
        outcome, entry = actual[location]
        paths = mismatch_paths(extended(entry["document"]), label.document) if outcome == label.outcome == "accepted" else []
        errors = sorted({(issue["field"], issue["code"]) for issue in entry.get("errors", [])})
        expected = sorted({(issue.field, issue.code) for issue in label.errors or []})
        rows.append({"case_id": case.case.id, "method": method, "row": label.row, "location": location,
            "expected_outcome": label.outcome, "actual_outcome": outcome,
            "correct": outcome == label.outcome and not paths and errors == expected,
            "mismatch_paths": paths, "expected_errors": expected, "actual_errors": errors,
            "incorrect_accepted_document": outcome == label.outcome == "accepted" and bool(paths),
            "unsafe_acceptance": outcome == "accepted" and label.outcome != "accepted"})
    return rows


def evaluate_model(manifest_path: Path, *, model_path: Path, split: str, output: Path):
    if split not in {"development", "test"}:
        raise ValueError("Evaluate a frozen model on development or test, never train")
    if output.exists():
        raise ValueError("Choose a new output directory; existing experiments are never overwritten")
    model = load_model(model_path)
    path = manifest_path.resolve()
    manifest, manifest_sha = load_manifest(path)
    specs = [case for case in manifest.cases if case.split == split]
    if not specs:
        raise ValueError(f"No cases belong to split {split}")
    started = time.perf_counter()
    cases = collect(path.parent, specs)
    provenance = model.definition.provenance
    ensure_unseen(cases, provenance.train, "training")
    if split == "test":
        ensure_unseen(cases, provenance.development, "threshold-selection development")
    names = [*METHODS, model.definition.parameters.kind]
    fields, rows, blocked = [], [], []
    prediction_seconds = {name: 0.0 for name in names}
    cache = {}
    for case in cases:
        # Oracle conversion is kept separate from predictions for every method.
        oracle = [{"dataset_id": case.dataset.id, "source": f.source, "target": f.target, "confirmed": True} for f in case.labels.fields]
        for name in ["oracle", *names]:
            if name == "oracle":
                bindings = oracle
            else:
                before = time.perf_counter()
                suggestions = (suggest_mappings([case.profile], case.schema, method=name) if name in METHODS else
                    predict_mappings([case.profile], case.schema, model.definition, score_cache=cache))
                prediction_seconds[name] += time.perf_counter() - before
                fields.extend(field_rows(case, suggestions, name))
                bindings = [{key: suggestion[key] for key in ("dataset_id", "source", "target", "confirmed")} for suggestion in suggestions]
                # Only an in-memory diagnostic conversion. No approved plan is exported or applied.
                bindings = [{**binding, "confirmed": True} for binding in bindings]
            try:
                plan = ReviewPlan.model_validate({"schema": case.schema.model_dump(), "reviewed": True, "mappings": bindings})
                preview = build_preview([case.dataset], plan)
                rows.extend(score_rows(case, preview, name))
            except ValueError as error:
                if name == "oracle":
                    raise
                blocked.append({"case_id": case.case.id, "method": name, "records": len(case.dataset.records),
                    "reason": str(error)[:500], "status": "mapping_review_required"})
    _, final_sha = load_manifest(path)
    if final_sha != manifest_sha:
        raise ValueError("Corpus manifest changed during evaluation")
    # Also reject a model file changed while the experiment was running.
    if load_model(model_path).sha256 != model.sha256:
        raise ValueError("Matcher changed during evaluation")
    total_records = sum(len(case.dataset.records) for case in cases)
    conversions = {}
    for name in ["oracle", *names]:
        selected = [row for row in rows if row["method"] == name]
        review_records = sum(item["records"] for item in blocked if item["method"] == name)
        conversions[name] = {**conversion_metrics(selected), "evaluated_records": len(selected),
            "total_records": total_records, "mapping_review_required_records": review_records,
            "conversion_coverage": ratio(len(selected), total_records),
            "all_record_accuracy": ratio(sum(row["correct"] for row in selected), total_records)}
    report = {"format": "docify.model-evaluation", "format_version": 1, "docify_version": __version__,
        "split": split, "model_sha256": model.sha256, "manifest_sha256": manifest_sha,
        "sources": source_summary(cases), "case_identities": [case.identity.model_dump() for case in cases],
        "uses_selection_sources": any(c.identity.source_group in {i.source_group for i in provenance.development}
            or c.identity.source_sha256 in {i.source_sha256 for i in provenance.development} for c in cases),
        "mapping": {name: metrics([row for row in fields if row["method"] == name]) for name in names},
        "conversion": conversions, "mapping_review_required": blocked, "prediction_seconds": prediction_seconds,
        "total_seconds": time.perf_counter() - started, "peak_process_rss_bytes": peak_rss(),
        "notes": ["Prediction timing includes candidate scoring/ranking and a per-model feature-score cache, excludes parsing/profiling and conversion.",
            "Peak RSS is the lifetime of this CLI process including imports and all cases; it is not incremental memory or database throughput.",
            "Predicted bindings are converted offline without enforcing review flags, solely to expose potential end-to-end errors; collisions require review and remain in the all-record denominator.",
            "Oracle conversion uses ground-truth mappings. Scores are uncalibrated. All suggestions remain unconfirmed.",
            "Development results can use threshold-selection sources and are not held-out test evidence. Source hashes cannot detect semantic derivatives with incorrect group labels.",
            "No MongoDB operations or changes to the production rule matcher, schemas, approvals or write path."]}
    text = ["# Frozen matcher evaluation", "", f"Split: {split}. Cases: {len(cases)}. Records: {total_records}.", "",
        "| Method | Mapping correct/total | Precision | Recall | F1 | Review flags |", "| --- | --- | --- | --- | --- | --- |"]
    for name, value in report["mapping"].items():
        def number(metric):
            return "n/a" if metric["value"] is None else f"{metric['value']:.3f}"
        accuracy = value["mapping_accuracy"]
        text.append(f"| {name} | {accuracy['numerator']}/{accuracy['denominator']} | {number(value['precision'])} | {number(value['recall'])} | {number(value['f1'])} | {value['suggestions_requiring_review']} |")
    text.extend(["", "See summary.json for oracle and predicted conversion, coverage, blocked mappings, timing definitions and source identities. Development and synthetic results are engineering/selection evidence, not a final generalization claim.", ""])
    publish(output, {"summary.json": report, "report.md": "\n".join(text),
        "field-results.jsonl": "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in fields),
        "row-results.jsonl": "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)})
    return report
