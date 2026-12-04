"""Audited labeled errors, unresolved proposals and paired comparisons offline."""
from __future__ import annotations

from collections import Counter, defaultdict
import html
import json
import math
from pathlib import Path
import random
from typing import Literal

from pydantic import Field, StrictInt

from .benchmark_support import MAX_REPORT_BYTES, csv_text, file_sha, read_json
from .evaluation import StrictModel, strict_json
from .training import publish
from .wdc_experiments import pair_metrics

ROW_FIELDS = ["method", "table_pair", "split", "source_index", "source_header", "source_type", "target_index",
    "target_header", "target_type", "label", "score", "predicted", "confirmed"]


class Prediction(StrictModel):
    table_pair: str = Field(min_length=1, max_length=128)
    split: Literal["development", "test"]
    method: str = Field(pattern=r"^[a-z][a-z-]{0,40}$")
    source_index: StrictInt = Field(ge=0, lt=500)
    source_header: str = Field(max_length=4096)
    source_type: str | None = Field(default=None, max_length=128)
    target_index: StrictInt = Field(ge=0, lt=500)
    target_header: str = Field(max_length=4096)
    target_type: str | None = Field(default=None, max_length=128)
    label: StrictInt | None = Field(ge=0, le=1)
    score: float = Field(ge=0, le=1, allow_inf_nan=False)
    predicted: bool
    confirmed: bool


def load_predictions(path):
    result, size = [], 0
    with path.open("rb") as handle:
        while raw := handle.readline(64 * 1024 + 1):
            size += len(raw)
            if size > MAX_REPORT_BYTES or len(raw) > 64 * 1024 or len(result) >= 550_000:
                raise ValueError("Predictions exceed diagnostic byte/row budgets")
            row = Prediction.model_validate(strict_json(raw)).model_dump()
            if row["confirmed"]:
                raise ValueError("Benchmark predictions must remain unconfirmed")
            result.append(row)
    if not result:
        raise ValueError("No benchmark predictions found")
    return result


def audit_predictions(summary, rows):
    if summary.get("format") not in {"docify.wdc-evaluation", "docify.benchmark-suite"} or summary.get("split") not in {"development", "test"}:
        raise ValueError("Unsupported benchmark summary")
    methods = summary.get("methods")
    if not isinstance(methods, dict) or not 1 <= len(methods) <= 11:
        raise ValueError("Invalid benchmark method inventory")
    grouped = {name: {} for name in methods}
    shared = {}
    for row in rows:
        name = row["method"]
        if name not in methods or row["split"] != summary["split"]:
            raise ValueError("Prediction method/split differs from summary")
        threshold = methods[name].get("threshold")
        if type(threshold) not in (int, float) or not math.isfinite(threshold) or not 0 <= threshold <= 1:
            raise ValueError("Invalid frozen threshold")
        if row["predicted"] != (row["score"] >= threshold):
            raise ValueError("Stored decision differs from the frozen threshold")
        key = row["table_pair"], row["source_index"], row["target_index"]
        if key in grouped[name]:
            raise ValueError("Duplicate prediction identity")
        basis = row["source_header"], row["target_header"], row["label"]
        if key in shared and shared[key] != basis:
            raise ValueError("Methods disagree about annotation/header identity")
        shared[key] = basis
        grouped[name][key] = row
    labeled_keys, unknown_keys, coverage = None, None, {}
    for name, pairs in grouped.items():
        known = {k for k, r in pairs.items() if r["label"] is not None}
        unknown = set(pairs) - known
        if not known or labeled_keys is not None and known != labeled_keys:
            raise ValueError("Methods must cover the same complete labeled population")
        labeled_keys = known
        metrics = pair_metrics([pairs[k] for k in sorted(known)])
        expected = methods[name]
        for key in ("true_positive", "false_positive", "false_negative", "true_negative", "labeled_positive_proposals_requiring_review"):
            if type(expected.get(key)) is not int or metrics[key] != expected[key]:
                raise ValueError("Prediction counts differ from summary")
        for key in ("precision", "recall", "f1", "accuracy"):
            if expected.get(key) != metrics[key]:
                raise ValueError("Prediction metric denominators differ from summary")
        n_unknown = expected.get("unknown_pairs")
        if type(n_unknown) is not int or n_unknown < 0 or expected.get("labeled_pairs") != len(known) or expected.get("total_candidate_pairs") != len(known) + n_unknown:
            raise ValueError("Invalid candidate population in summary")
        proposed = expected.get("unknown_positive_proposals_requiring_review")
        if type(proposed) is not int or not 0 <= proposed <= n_unknown or expected.get("all_positive_proposals_requiring_review") != metrics["labeled_positive_proposals_requiring_review"] + proposed:
            raise ValueError("Invalid unknown-proposal denominator")
        if (unknown or summary["format"] == "docify.benchmark-suite") and len(unknown) != n_unknown:
            raise ValueError("Partial unknown prediction details are not supported")
        if unknown and sum(pairs[k]["predicted"] for k in unknown) != proposed:
            raise ValueError("Unknown proposal details differ from summary")
        if unknown_keys is not None and unknown != unknown_keys:
            raise ValueError("Methods must have consistent unknown-detail coverage")
        unknown_keys = unknown
        coverage[name] = {"labeled_details": len(known), "unknown_details": len(unknown), "unknown_population": n_unknown,
            "unknown_detail_status": "complete" if len(unknown) == n_unknown else "not-recorded-in-legacy-output"}
    return grouped, coverage


def percentile(values, fraction):
    ordered = sorted(values)
    position = (len(ordered) - 1) * fraction
    lower = int(position); upper = min(lower + 1, len(ordered) - 1)
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def paired_bootstrap(grouped, baseline, repeats=2000, seed=42):
    if type(repeats) is not int or not 1 <= repeats <= 10_000 or type(seed) is not int or not 0 <= seed <= 2**32 - 1:
        raise ValueError("Invalid bootstrap repetitions or seed")
    counts, cases = {}, sorted({r["table_pair"] for r in grouped[baseline].values() if r["label"] is not None})
    for name, pairs in grouped.items():
        sums = {case: [0, 0, 0] for case in cases}
        for row in pairs.values():
            if row["label"] is None: continue
            index = 0 if row["label"] == 1 and row["predicted"] else 1 if row["label"] == 0 and row["predicted"] else 2 if row["label"] == 1 else None
            if index is not None: sums[row["table_pair"]][index] += 1
        counts[name] = [sums[c] for c in cases]
    rng = random.Random(seed)
    differences = {name: [] for name in grouped if name != baseline}
    for _ in range(repeats):
        sample = [rng.randrange(len(cases)) for _ in cases]
        values = {}
        for name, table in counts.items():
            tp, fp, fn = (sum(table[i][j] for i in sample) for j in range(3))
            denominator = 2 * tp + fp + fn
            values[name] = 2 * tp / denominator if denominator else None
        for name in differences:
            if values[name] is not None and values[baseline] is not None:
                differences[name].append(values[name] - values[baseline])
    return {"baseline": baseline, "seed": seed, "requested_replicates": repeats, "clusters": len(cases),
        "rng": "Python random.Random / randrange", "differences": {name: {"valid_replicates": len(v),
            "percentile_95": [percentile(v, .025), percentile(v, .975)] if v else None} for name, v in differences.items()},
        "scope": "Exploratory paired table-pair cluster bootstrap of labeled micro-F1 differences. Unknown pairs excluded. Independent-cluster assumption unverified; no multiple-comparison adjustment, training-seed uncertainty or significance claim. RNG differs from the paper's NumPy analysis."}


def table_html(headers, rows):
    escape = lambda value: html.escape(str(value), quote=True)
    return "<table><thead><tr>" + "".join("<th>" + escape(h) + "</th>" for h in headers) + "</tr></thead><tbody>" + "".join(
        "<tr>" + "".join("<td>" + escape(v) + "</td>" for v in row) + "</tr>" for row in rows) + "</tbody></table>"


def analyze_data(summary, rows, *, baseline, bootstrap_repeats=2000, detail_limit=200):
    if type(detail_limit) is not int or not 0 <= detail_limit <= 2000:
        raise ValueError("Detail preview limit must be between 0 and 2,000")
    grouped, coverage = audit_predictions(summary, rows)
    if baseline not in grouped:
        raise ValueError("Choose a baseline present in this frozen comparison")
    errors, unresolved, disagreements = [], [], []
    tables, fields = {}, {}
    comparisons = {name: Counter() for name in grouped if name != baseline}
    for name, pairs in grouped.items():
        for key, row in pairs.items():
            table_key = name, row["table_pair"]
            field_key = name, row["table_pair"], row["source_index"]
            table = tables.setdefault(table_key, {"method": name, "table_pair": row["table_pair"], "labeled_pairs": 0, "false_positives": 0, "false_negatives": 0, "unknown_proposals_recorded": 0})
            field = fields.setdefault(field_key, {"method": name, "table_pair": row["table_pair"], "source_index": row["source_index"],
                "source_header": row["source_header"], "source_type": row["source_type"], "labeled_pairs": 0, "false_positives": 0, "false_negatives": 0})
            if row["label"] is None:
                if row["predicted"]: unresolved.append(row); table["unknown_proposals_recorded"] += 1
            else:
                table["labeled_pairs"] += 1; field["labeled_pairs"] += 1
                if row["predicted"] != bool(row["label"]):
                    error = "false_positive" if row["predicted"] else "false_negative"
                    errors.append({**row, "error": error})
                    table[error + "s"] += 1; field[error + "s"] += 1
            if name != baseline and row["predicted"] != grouped[baseline][key]["predicted"]:
                before = grouped[baseline][key]
                winner = "unresolved" if row["label"] is None else "baseline_correct" if before["predicted"] == bool(row["label"]) else "other_correct"
                comparisons[name][winner] += 1
                disagreements.append({**row, "baseline": baseline, "baseline_score": before["score"],
                    "baseline_predicted": before["predicted"], "outcome": winner})
    field_rows, table_rows = list(fields.values()), list(tables.values())
    report = {"format": "docify.benchmark-analysis", "format_version": 1, "split": summary["split"], "baseline": baseline,
        "diagnostic_coverage": coverage, "labeled_error_counts": {name: {"false_positive": summary["methods"][name]["false_positive"],
            "false_negative": summary["methods"][name]["false_negative"]} for name in grouped},
        "disagreements": {name: {key: values[key] for key in ("baseline_correct", "other_correct", "unresolved")} for name, values in comparisons.items()},
        "bootstrap": paired_bootstrap(grouped, baseline, bootstrap_repeats),
        "detail_preview_limit": detail_limit, "error_previews": errors[:detail_limit], "disagreement_previews": disagreements[:detail_limit],
        "notes": ["Only explicit labels define false positives/negatives. Unknown proposals are unresolved, never treated as errors or negatives.",
            "Types are inferred diagnostic evidence, not type ground truth. No original cell samples exported; column headers may still be sensitive.",
            "Use development diagnostics for model design. Previously inspected test output remains regression evidence, not a new selection set.",
            "CSV strings with formula prefixes are apostrophe-escaped; numeric metrics are unchanged. HTML escapes source text and has no scripts or external assets."]}
    if any(c["unknown_detail_status"] != "complete" for c in coverage.values()):
        report["notes"].append("Legacy output did not save unknown-pair details. Empty unknown-proposals.csv and zero unknown_proposals_recorded values mean details are unavailable; the quality table still reports original aggregate proposal counts.")
    quality = [[name, *(f"{m[k]['value']:.3f}" if m[k]["value"] is not None else "n/a" for k in ("precision", "recall", "f1")),
        m["false_positive"], m["false_negative"], m["unknown_positive_proposals_requiring_review"], m["all_positive_proposals_requiring_review"]] for name, m in summary["methods"].items()]
    headers = ["Method", "Precision", "Recall", "F1", "Labeled FP", "Labeled FN", "Unknown proposals", "All proposals"]
    body = "<h1>Frozen benchmark comparison</h1><p>Split: " + html.escape(summary["split"]) + ". Baseline: " + html.escape(baseline) + ". All proposals remain unconfirmed.</p>" + table_html(headers, quality)
    body += "<h2>Labeled errors</h2><p>Preview only; complete bounded CSV files are exported alongside this report. Unknown pairs are separate.</p>"
    body += table_html(["Method", "Table", "Source column", "Target column", "Error", "Score"], [[r["method"], r["table_pair"], f"{r['source_index']}: {r['source_header']}", f"{r['target_index']}: {r['target_header']}", r["error"], f"{r['score']:.6f}"] for r in errors[:detail_limit]])
    body += "<h2>Disagreements with baseline</h2>" + table_html(["Method", "Baseline correct", "Other correct", "Unresolved"], [[name, c["baseline_correct"], c["other_correct"], c["unresolved"]] for name, c in report["disagreements"].items()])
    body += "<h2>Interpretation</h2><ul>" + "".join("<li>" + html.escape(note) + "</li>" for note in report["notes"]) + "</ul>"
    document = '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'"><title>Docify benchmark analysis</title><style>body{font:15px system-ui,sans-serif;color:#172b45;max-width:1200px;margin:36px auto;padding:0 24px}h1,h2{color:#243d61}table{border-collapse:collapse;width:100%;margin:18px 0 30px}th,td{text-align:left;border-bottom:1px solid #dbe2ec;padding:9px;overflow-wrap:anywhere}th{background:#eef3fa}p,li{line-height:1.5}</style><body>' + body + "</body></html>"
    markdown = ["# Frozen benchmark comparison", "", f"Split: {summary['split']}. Baseline: {baseline}. All proposals unconfirmed.", "",
        "| " + " | ".join(headers) + " |", "| " + " | ".join("---" for _ in headers) + " |"]
    markdown.extend("| " + " | ".join(html.escape(str(v)).replace("|", "&#124;").replace("\n", " ") for v in row) + " |" for row in quality)
    markdown += ["", "See analysis.json for audited counts, diagnostic coverage, disagreements and exploratory bootstrap intervals.", "", *["- " + n for n in report["notes"]], ""]
    return {"analysis.json": report, "errors.csv": csv_text(errors, [*ROW_FIELDS, "error"]),
        "unknown-proposals.csv": csv_text(unresolved, ROW_FIELDS), "disagreements.csv": csv_text(disagreements, [*ROW_FIELDS, "baseline", "baseline_score", "baseline_predicted", "outcome"]),
        "errors-by-table.csv": csv_text(table_rows, ["method", "table_pair", "labeled_pairs", "false_positives", "false_negatives", "unknown_proposals_recorded"]),
        "errors-by-field.csv": csv_text(field_rows, ["method", "table_pair", "source_index", "source_header", "source_type", "labeled_pairs", "false_positives", "false_negatives"]),
        "report.md": "\n".join(markdown), "report.html": document}


def analyze_benchmark(run, *, output, baseline="tfidf", bootstrap_repeats=2000, detail_limit=200):
    if output.exists():
        raise ValueError("Choose a new analysis directory; existing results are never overwritten")
    summary_path = run / "summary.json"
    summary = read_json(summary_path)
    predictions = run / ("candidate-results.jsonl" if summary.get("format") == "docify.benchmark-suite" else "pair-results.jsonl")
    original = file_sha(summary_path), file_sha(predictions)
    files = analyze_data(summary, load_predictions(predictions), baseline=baseline, bootstrap_repeats=bootstrap_repeats, detail_limit=detail_limit)
    files["analysis.json"]["source_sha256"] = {"summary": original[0], "predictions": original[1]}
    if original != (file_sha(summary_path), file_sha(predictions)):
        raise ValueError("Saved evaluation changed during analysis")
    publish(output, files)
    return files["analysis.json"]
