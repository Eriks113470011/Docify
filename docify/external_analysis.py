"""Audit saved development comparisons without scoring, fitting or database access."""
from __future__ import annotations

from collections import Counter, defaultdict
import html
import math
from pathlib import Path
from typing import Literal

from pydantic import Field, StrictInt

from .benchmark_analysis import paired_bootstrap, table_html
from .benchmark_support import MAX_REPORT_BYTES, csv_text, file_sha, read_json
from .evaluation import StrictModel, strict_json
from .external_matching import summarize
from .matching_model import digest
from .training import publish


class ExternalPrediction(StrictModel):
    table_pair: str = Field(min_length=1, max_length=128)
    split: Literal["development", "test"]
    method: str = Field(pattern=r"^[a-z][a-z-]{0,40}$")
    source_index: StrictInt = Field(ge=0, lt=500)
    source_header: str = Field(max_length=4096)
    target_index: StrictInt = Field(ge=0, lt=500)
    target_header: str = Field(max_length=4096)
    label: StrictInt | None = Field(ge=0, le=1)
    score: float | None = Field(ge=0, le=1, allow_inf_nan=False)
    returned: bool
    predicted: bool
    confirmed: bool


def development_only(summary):
    if summary.get("format") != "docify.external-benchmark" or type(summary.get("format_version")) is not int or summary["format_version"] != 1:
        raise ValueError("Expected an external benchmark summary, format version 1")
    if summary.get("split") != "development" or summary.get("purpose") != "development":
        raise ValueError("This error-analysis workflow accepts development runs only; keep regression out of model selection")


def load_external_predictions(path):
    rows, size = [], 0
    with path.open("rb") as handle:
        while raw := handle.readline(64 * 1024 + 1):
            size += len(raw)
            if size > MAX_REPORT_BYTES or len(raw) > 64 * 1024 or len(rows) >= 550_000:
                raise ValueError("External predictions exceed diagnostic byte/row budgets")
            row = ExternalPrediction.model_validate(strict_json(raw)).model_dump()
            if row["confirmed"] or row["returned"] != (row["score"] is not None) or row["predicted"] and not row["returned"]:
                raise ValueError("Invalid unconfirmed proposal or nullable-score availability")
            rows.append(row)
    if not rows:
        raise ValueError("No external candidate evidence found")
    return rows


def audit_external(summary, plan, rows):
    development_only(summary)
    if plan.get("format") != "docify.external-plan" or type(plan.get("format_version")) is not int or plan["format_version"] != 1 or plan.get("split") != "development" or plan.get("purpose") != "development":
        raise ValueError("Frozen plan is not a supported development comparison")
    methods = summary.get("methods")
    specs = plan.get("methods", [])
    if not isinstance(methods, dict) or not 1 <= len(methods) <= 11 or len(specs) != len(methods):
        raise ValueError("Invalid frozen method inventory")
    indexed = {s["name"]: s for s in specs}
    if set(indexed) != set(methods):
        raise ValueError("Summary methods differ from the frozen plan")
    grouped, shared, headers = {name: {} for name in methods}, {}, {}
    for raw in rows:
        row = ExternalPrediction.model_validate(raw).model_dump()
        name = row["method"]
        if name not in methods or row["split"] != "development" or row["confirmed"]:
            raise ValueError("Prediction method, split or confirmation differs from the frozen comparison")
        if row["returned"] != (row["score"] is not None) or row["predicted"] and not row["returned"]:
            raise ValueError("Invalid nullable-score availability")
        spec, result = indexed[name], methods[name]
        kind, threshold = spec.get("type"), spec.get("threshold")
        if kind != result.get("type") or digest(threshold) != digest(result.get("threshold")):
            raise ValueError("Method decision policy differs from the frozen plan")
        if kind == "external":
            if threshold is not None:
                raise ValueError("Native external proposals require a null threshold")
            decision = row["returned"]
        elif kind == "docify":
            if type(threshold) not in (int, float) or not math.isfinite(threshold) or not 0 <= threshold <= 1 or not row["returned"]:
                raise ValueError("Invalid frozen Docify threshold or incomplete score matrix")
            decision = row["score"] >= threshold
        else:
            raise ValueError("Unknown frozen method type")
        if row["predicted"] != decision:
            raise ValueError("Stored decision differs from the frozen decision policy")
        key = row["table_pair"], row["source_index"], row["target_index"]
        if key in grouped[name]:
            raise ValueError("Duplicate external prediction identity")
        basis = row["source_header"], row["target_header"], row["label"]
        if key in shared and shared[key] != basis:
            raise ValueError("Methods disagree about header or label identity")
        for side in ("source", "target"):
            column = row["table_pair"], side, row[side + "_index"]
            if column in headers and headers[column] != row[side + "_header"]:
                raise ValueError("One positional column has inconsistent headers")
            headers[column] = row[side + "_header"]
        shared[key], grouped[name][key] = basis, row
    cases = defaultdict(list)
    for key in shared:
        cases[key[0]].append(key)
    for keys in cases.values():
        source, target = {k[1] for k in keys}, {k[2] for k in keys}
        if source != set(range(len(source))) or target != set(range(len(target))) or len(keys) != len(source) * len(target):
            raise ValueError("Candidate evidence must contain complete positional matrices")
    for name, own in grouped.items():
        if set(own) != set(shared):
            raise ValueError("Methods do not cover the same complete candidate population")
        metrics = summarize(list(own.values()))
        if any(digest(methods[name].get(k)) != digest(value) for k, value in metrics.items()):
            raise ValueError("Candidate counts, metrics or denominators differ from summary")
    labels = [basis[2] for basis in shared.values()]
    population = {"table_pairs": len(cases), "tables": 2 * len(cases), "labeled_pairs": sum(v is not None for v in labels),
        "positive_labels": labels.count(1), "negative_labels": labels.count(0)}
    if any(digest(summary.get("evaluated", {}).get(k)) != digest(value) for k, value in population.items()):
        raise ValueError("Summary evaluated population differs from saved candidates")
    return grouped, population


DETAIL_FIELDS = ["category", "table_pair", "source_index", "source_header", "target_index", "target_header", "label",
    "baseline", "baseline_score", "baseline_returned", "baseline_predicted", "method", "method_score", "method_returned", "method_predicted"]


def compare_external(grouped, *, baseline, method, bootstrap_repeats=2000, detail_limit=100):
    if baseline == method or baseline not in grouped or method not in grouped:
        raise ValueError("Choose two different methods present in the saved comparison")
    if type(detail_limit) is not int or not 0 <= detail_limit <= 2000:
        raise ValueError("Detail preview limit must be between 0 and 2,000")
    counts = {name: Counter() for name in ("positive", "negative", "unknown")}
    details, tables = [], defaultdict(Counter)
    for key in sorted(grouped[method]):
        row, before = grouped[method][key], grouped[baseline][key]
        label = row["label"]
        group = "unknown" if label is None else "positive" if label == 1 else "negative"
        if label is None:
            category = "both_propose" if row["predicted"] and before["predicted"] else "method_only_proposes" if row["predicted"] else "baseline_only_proposes" if before["predicted"] else "neither_proposes"
        else:
            a, b = before["predicted"] == bool(label), row["predicted"] == bool(label)
            category = "both_correct" if a and b else "baseline_only_correct" if a else "method_only_correct" if b else "both_wrong"
        counts[group][category] += 1
        tables[row["table_pair"]][group + "_" + category] += 1
        if category in {"baseline_only_correct", "method_only_correct", "both_wrong", "baseline_only_proposes", "method_only_proposes"}:
            details.append({"category": group + "_" + category,
                **{k: row[k] for k in ("table_pair", "source_index", "source_header", "target_index", "target_header", "label")},
                "baseline": baseline, "baseline_score": before["score"], "baseline_returned": before["returned"], "baseline_predicted": before["predicted"],
                "method": method, "method_score": row["score"], "method_returned": row["returned"], "method_predicted": row["predicted"]})
    known_keys = ("both_correct", "baseline_only_correct", "method_only_correct", "both_wrong")
    unknown_keys = ("both_propose", "baseline_only_proposes", "method_only_proposes", "neither_proposes")
    outcomes = {g: {k: counts[g][k] for k in known_keys} for g in ("positive", "negative")}
    outcomes["unknown"] = {k: counts["unknown"][k] for k in unknown_keys}
    metrics = {name: summarize(list(grouped[name].values())) for name in (baseline, method)}
    bootstrap = paired_bootstrap({name: grouped[name] for name in (baseline, method)}, baseline, repeats=bootstrap_repeats)
    f1, base_f1 = metrics[method]["f1"]["value"], metrics[baseline]["f1"]["value"]
    interval = bootstrap["differences"][method]["percentile_95"]
    report = {"format": "docify.external-analysis", "format_version": 1, "split": "development", "baseline": baseline, "method": method,
        "audited_methods": list(grouped), "metrics": metrics, "outcomes": outcomes, "bootstrap": bootstrap,
        "f1_difference_points": None if f1 is None or base_f1 is None else 100 * (f1 - base_f1),
        "exploratory_95_interval_points": None if interval is None else [100 * value for value in interval],
        "details": details[:detail_limit], "detail_preview_limit": detail_limit,
        "notes": ["Development-only diagnostics of existing frozen predictions; no rescoring, training, threshold search or database writes.",
            "Explicit labels only. Unknown proposals are unresolved, not false positives. Native missing scores remain null.",
            "Baseline and method scores have different meanings and must not be treated as calibrated comparable probabilities.",
            "Example rows describe supplied pair labels, not verified conversion correctness, user review time or universal synonym rules.",
            "Bootstrap intervals are exploratory paired table-pair cluster intervals; cluster independence is unverified and they do not establish significance or independent generalization.",
            "The input checks detect inconsistent or accidentally changed evidence; self-computed hashes are not author authentication."]}
    quality_headers = ["Method", "TP", "FP", "FN", "Precision", "Recall", "F1", "Unknown proposals"]
    quality = [[name, *(m[k] for k in ("true_positive", "false_positive", "false_negative")),
        *("N/A" if m[k]["value"] is None else f"{m[k]['value']:.4f}" for k in ("precision", "recall", "f1")),
        m["unknown_positive_proposals_requiring_review"]] for name, m in metrics.items()]
    outcome_rows = [[g, *(outcomes[g][k] for k in known_keys)] for g in ("positive", "negative")]
    preview = [[r["category"], r["table_pair"], r["source_header"], r["target_header"],
        "N/A" if r["baseline_score"] is None else f"{r['baseline_score']:.4f}",
        "N/A" if r["method_score"] is None else f"{r['method_score']:.4f}"] for r in report["details"]]
    body = "<h1>Development matching error analysis</h1><p>Baseline: " + html.escape(baseline) + ". Compared method: " + html.escape(method) + ". All saved methods audited.</p>"
    body += table_html(quality_headers, quality)
    body += "<h2>Paired labeled outcomes</h2>" + table_html(["Label group", "Both correct", "Baseline only correct", "Method only correct", "Both wrong"], outcome_rows)
    body += "<h2>Unknown outcomes</h2>" + table_html(["Outcome", "Pairs"], list(outcomes["unknown"].items()))
    body += "<h2>Error examples</h2><p>Preview only; complete bounded CSV exports are alongside this report.</p>" + table_html(["Category", "Table", "Source", "Target", "Baseline score", "Method score"], preview)
    interval_text = "N/A" if interval is None else f"{100 * interval[0]:.2f} to {100 * interval[1]:.2f} percentage points"
    body += "<h2>Exploratory uncertainty</h2><p>Method minus baseline F1, paired table-pair cluster bootstrap 95% interval: " + html.escape(interval_text) + ". This is not an independent holdout or a significance claim.</p>"
    body += "<h2>Interpretation limits</h2><ul>" + "".join("<li>" + html.escape(note) + "</li>" for note in report["notes"]) + "</ul>"
    document = '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'"><title>Development error analysis</title><style>body{font:16px system-ui;margin:2rem;line-height:1.5;color:#172b45}table{border-collapse:collapse;margin-bottom:2rem}td,th{padding:.6rem;border:1px solid #ccd5df;text-align:left;overflow-wrap:anywhere}th{background:#eef3fa}</style></head><body>' + body + '</body></html>'
    md = "# Development matching error analysis\n\nBaseline: " + baseline + ". Compared method: " + method + ".\n\n"
    md += "| " + " | ".join(quality_headers) + " |\n| " + " | ".join("---" for _ in quality_headers) + " |\n"
    md += "\n".join("| " + " | ".join(map(str, row)) + " |" for row in quality) + "\n\n"
    md += "Paired outcomes and exploratory intervals are in analysis.json; complete errors are in CSV exports.\n\n" + "\n".join("- " + note for note in report["notes"]) + "\n"
    table_fields = ["table_pair", *[g + "_" + k for g in ("positive", "negative") for k in known_keys], *["unknown_" + k for k in unknown_keys]]
    files = {"analysis.json": report, "report.html": document, "report.md": md,
        "errors.csv": csv_text([r for r in details if r["label"] is not None], DETAIL_FIELDS),
        "unknown-disagreements.csv": csv_text([r for r in details if r["label"] is None], DETAIL_FIELDS),
        "errors-by-table.csv": csv_text([{"table_pair": name, **{k: own[k] for k in table_fields[1:]}} for name, own in sorted(tables.items())], table_fields)}
    for filename, category in (("missed-by-method.csv", "positive_baseline_only_correct"),
            ("missed-by-baseline.csv", "positive_method_only_correct"), ("extra-false-positives.csv", "negative_baseline_only_correct"),
            ("baseline-false-positives.csv", "negative_method_only_correct"), ("shared-errors.csv", None)):
        files[filename] = csv_text([r for r in details if r["category"] == category or category is None and r["category"].endswith("_both_wrong")], DETAIL_FIELDS)
    return files


def analyze_external(run, *, output, baseline="valentine-coma-values", method="tfidf", bootstrap_repeats=2000, detail_limit=100):
    run, output = Path(run), Path(output)
    if output.exists():
        raise ValueError("Choose a new analysis directory; existing results are never overwritten")
    names = ("summary.json", "plan.json", "run-state.json", "candidate-results.jsonl")
    source = {}
    for name in names:
        path = run / name
        if path.is_symlink() or not path.is_file() or path.stat().st_size > (MAX_REPORT_BYTES if name.endswith(".jsonl") else 4 * 1024 * 1024):
            raise ValueError("Missing, linked or oversized external comparison evidence: " + name)
        source[name] = file_sha(path)
        if name == "summary.json":
            summary = read_json(path)
            development_only(summary)
    plan, state = read_json(run / "plan.json"), read_json(run / "run-state.json")
    definition, plan_sha = plan.get("definition", {}), plan.get("sha256")
    if (digest(definition) != plan_sha or summary.get("plan_sha256") != plan_sha or state.get("plan_sha256") != plan_sha or
            state.get("status") != "complete" or state.get("summary_sha256") != source["summary.json"]):
        raise ValueError("Only a complete, checksum-consistent external run can be analyzed")
    grouped, population = audit_external(summary, definition, load_external_predictions(run / "candidate-results.jsonl"))
    files = compare_external(grouped, baseline=baseline, method=method, bootstrap_repeats=bootstrap_repeats, detail_limit=detail_limit)
    files["analysis.json"].update(evaluated=population, source_sha256=source, source_plan_sha256=plan_sha,
        analysis_implementation_sha256=file_sha(Path(__file__)))
    if any(file_sha(run / name) != checksum for name, checksum in source.items()):
        raise ValueError("Saved external comparison changed during analysis")
    publish(output, files)
    return files["analysis.json"]
