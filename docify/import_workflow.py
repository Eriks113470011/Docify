"""Shared conversion, review simulation and exact business-fact audits."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import time

from .engine import build_preview, extended
from .evaluation import mismatch_paths, ratio
from .models import ReviewPlan


def preview_for(dataset, schema, mappings):
    # Approval here is an explicitly simulated benchmark action in BOTH arms.
    # No production UI approval state is changed or inferred from a score.
    plan = ReviewPlan.model_validate({"schema": schema.model_dump(), "reviewed": True,
        "mappings": [{"dataset_id": dataset.id, "source": source, "target": target, "confirmed": True}
            for source, target in mappings.items()]})
    return build_preview([dataset], plan)


def audit_fields(decisions, labels):
    truth = {f.source: f.target for f in labels.fields}
    rows = []
    for item in decisions:
        expected = truth[item["source"]]
        ranked = [c["target"] for c in item["candidates"]]
        rows.append({"source": item["source"], "expected": expected, "proposed": item["target"],
            "correct": item["target"] == expected, "abstained": item["target"] is None,
            "positive_rank": ranked.index(expected)+1 if expected in ranked else None,
            "correction": ("none" if item["target"] == expected else "skip" if expected is None else
                "assign" if item["target"] is None else "replace")})
    positives = [r for r in rows if r["expected"] is not None]
    tp = sum(r["proposed"] == r["expected"] for r in positives)
    fp = sum(r["proposed"] is not None and not r["correct"] for r in rows)
    fn = len(positives)-tp
    metrics = {"fields_checked_by_oracle": len(rows), "correct_field_decisions": sum(r["correct"] for r in rows),
        "mapping_corrections": sum(not r["correct"] for r in rows), "wrong_nonempty_mappings": fp,
        "missed_positive_mappings": fn, "true_positive": tp, "false_positive": fp, "false_negative": fn,
        "precision": ratio(tp, tp+fp), "recall": ratio(tp, tp+fn), "f1": ratio(2*tp, 2*tp+fp+fn),
        "positive_recall_at_1": ratio(sum(r["positive_rank"] == 1 for r in positives), len(positives)),
        "positive_recall_at_3": ratio(sum(r["positive_rank"] is not None and r["positive_rank"] <= 3 for r in positives), len(positives)),
        "exact_mapping": all(r["correct"] for r in rows)}
    return metrics, rows


def audit_rows(dataset, preview, labels):
    actual = {}
    for category, outcome in (("accepted", "accepted"), ("rejected", "rejected"), ("duplicates", "duplicate")):
        for entry in preview[category]:
            actual[entry["source"]["location"]] = outcome, entry
    rows = []
    for label in labels.rows:
        outcome, entry = actual[dataset.records[label.row-1].location]
        paths = mismatch_paths(extended(entry["document"]), label.document) if outcome == label.outcome == "accepted" else []
        errors = sorted({(e["field"], e["code"]) for e in entry.get("errors", [])})
        expected_errors = sorted({(e.field, e.code) for e in label.errors or []})
        rows.append({"row": label.row, "expected_outcome": label.outcome, "actual_outcome": outcome,
            "correct": outcome == label.outcome and not paths and errors == expected_errors,
            "mismatch_paths": paths, "unsafe_acceptance": outcome == "accepted" and label.outcome != "accepted",
            "incorrect_accepted_document": outcome == label.outcome == "accepted" and bool(paths)})
    return {"row_accuracy": ratio(sum(r["correct"] for r in rows), len(rows)),
        "unsafe_acceptances": sum(r["unsafe_acceptance"] for r in rows),
        "incorrect_accepted_documents": sum(r["incorrect_accepted_document"] for r in rows),
        "mismatched_rows": sum(not r["correct"] for r in rows), "preview": preview["summary"]}, rows


def canonical_state(documents, key):
    from bson import json_util
    def utc(value):
        # PyMongo's default reads are naive UTC, not local machine time. The
        # business audit must be identical on a Mac and a UTC Linux worker.
        if isinstance(value, datetime) and value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        if isinstance(value, dict): return {k: utc(v) for k, v in value.items()}
        if isinstance(value, list): return [utc(v) for v in value]
        return value
    result = {}
    for document in documents:
        if not isinstance(document, dict):
            raise ValueError("Business-state audit requires document objects")
        # Retained destination fields can contain BSON values such as Int64.
        # Compare their business JSON forms, while keeping bool/int distinct.
        business = {k: v for k, v in document.items() if k not in {"_id", "__docify"}}
        doc = json.loads(json_util.dumps(extended(utc(business)), json_options=json_util.RELAXED_JSON_OPTIONS))
        value = doc.get(key)
        identity = (type(value).__name__, str(value))
        if (not isinstance(value, (str, int)) or isinstance(value, bool)
                or isinstance(value, str) and not value.strip() or identity in result):
            raise ValueError("Business-state audit requires unique nonempty typed record keys")
        result[identity] = doc
    return result


def audit_state(actual, expected, key):
    left, right = canonical_state(actual, key), canonical_state(expected, key)
    missing, extra = right.keys()-left.keys(), left.keys()-right.keys()
    changed = sum(bool(mismatch_paths(left[k], right[k])) for k in left.keys() & right.keys())
    return {"correct": not missing and not extra and changed == 0, "actual_documents": len(left),
        "expected_documents": len(right), "missing_documents": len(missing), "extra_documents": len(extra),
        "mismatched_documents": changed}


def projected_state(initial, preview):
    """Offline projection of upsert semantics; never called a MongoDB result."""
    key = preview["schema"]["record_key"]
    state = canonical_state(initial, key)
    for entry in preview["accepted"]:
        doc = extended(entry["document"])
        identity = (type(doc[key]).__name__, str(doc[key]))
        state[identity] = {**state.get(identity, {}), **doc}
    return list(state.values())


def import_to_owned_collection(preview, collection, *, batch_size=500, journal=False, unique_check_mode="row-wise"):
    """Actual app comparison, destination validation, unique checks and writes."""
    from .comparison import compare_preview
    from .mongo import import_comparison
    from .preflight import attach_preflight
    from .unique_check import attach_unique_check
    if type(batch_size) is not int or not 1 <= batch_size <= 500:
        raise ValueError("Shared import chunks must be in 1..500")
    totals = {"attempted": 0, "inserted": 0, "matched": 0, "modified": 0, "unchanged": 0,
        "chunks": 0, "complete": True}
    stages = {k: 0. for k in ("comparison_seconds", "destination_validation_seconds", "unique_validation_seconds",
        "journal_seconds", "guarded_import_seconds")}
    guarded = {k: 0. for k in ("comparison_recheck_seconds", "destination_recheck_seconds", "unique_recheck_seconds",
        "destination_setup_seconds", "write_preparation_seconds", "bulk_write_seconds")}
    # The app's unique-index checker supports <=1,000 planned writes per review.
    for offset in range(0, len(preview["accepted"]), batch_size):
        chunk = {**preview, "accepted": preview["accepted"][offset:offset+batch_size]}
        before = time.perf_counter(); review = compare_preview(chunk, collection)
        stages["comparison_seconds"] += time.perf_counter()-before
        before = time.perf_counter(); attach_preflight(chunk, collection, review)
        stages["destination_validation_seconds"] += time.perf_counter()-before
        before = time.perf_counter(); attach_unique_check(chunk, collection, review, mode=unique_check_mode)
        stages["unique_validation_seconds"] += time.perf_counter()-before
        run_id = None
        if journal:
            before = time.perf_counter()
            from .history import start_run, finish_run, get_run
            run_id = start_run({"destination": {"database": collection.database.name, "collection": collection.name},
                "mode": "import-comparison-benchmark", "record_key": preview["schema"]["record_key"],
                "accepted": len(chunk["accepted"]), "destination_validation": review["report"]["destination_validation"],
                "unique_validation": review["report"]["unique_validation"]})
            stages["journal_seconds"] += time.perf_counter()-before
        try:
            before = time.perf_counter()
            report = import_comparison(chunk, collection, review, batch_size=batch_size, timings=guarded)
            stages["guarded_import_seconds"] += time.perf_counter()-before
        except BaseException:
            if run_id: finish_run(run_id, {"complete": False, "counts_known": False}, status="failed")
            raise
        if run_id:
            before = time.perf_counter()
            finish_run(run_id, report)
            if get_run(run_id)["status"] != "completed":
                raise ValueError("Benchmark import journal did not record completion")
            stages["journal_seconds"] += time.perf_counter()-before
        if not report["complete"]:
            raise ValueError("Shared app importer did not complete its reviewed benchmark writes")
        for name in ("attempted", "inserted", "matched", "modified", "unchanged"):
            totals[name] += report[name]
        totals["chunks"] += 1
    totals["journal_verified"] = journal
    totals["stage_seconds"] = stages
    totals["guarded_stage_seconds"] = guarded
    totals["unique_check_mode"] = unique_check_mode
    return totals
