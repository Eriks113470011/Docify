"""Local reports retaining sparse native proposals and partial-label evidence."""
from __future__ import annotations

import html
import json

from .benchmark_support import MAX_REPORT_BYTES, csv_text, read_json


def publish_reports(output, report, references):
    rows, errors, unknown, size = [], [], [], 0
    base = report["methods"][report["baseline"]]
    with (output / "candidate-results.jsonl").open("x", encoding="utf-8") as handle:
        for method, path in references.items():
            predictions = read_json(path, MAX_REPORT_BYTES)
            for row in predictions:
                line = json.dumps(row, ensure_ascii=False, allow_nan=False, sort_keys=True) + "\n"
                size += len(line.encode())
                if size > MAX_REPORT_BYTES:
                    raise ValueError("Combined candidate evidence exceeds 64 MiB")
                handle.write(line)
                if row["label"] is None and row["predicted"]:
                    unknown.append(row)
                elif row["label"] is not None and bool(row["label"]) != row["predicted"]:
                    errors.append(row)
            result = report["methods"][method]
            for mode, timing in result["modes"].items():
                base_seconds = base["modes"][mode]["matching_seconds"]["median"]
                f1, base_f1 = result["f1"]["value"], base["f1"]["value"]
                rows.append({"method": method, "mode": mode, "precision": result["precision"]["value"],
                    "recall": result["recall"]["value"], "f1": f1,
                    "f1_points_vs_baseline": None if f1 is None or base_f1 is None else 100 * (f1 - base_f1),
                    "matching_median_seconds": timing["matching_seconds"]["median"],
                    "matching_time_reduction_percent": 100 * (1 - timing["matching_seconds"]["median"] / base_seconds) if base_seconds else None,
                    "worker_peak_median_mib": timing["worker_peak_rss_bytes"]["median"] / 2**20,
                    "worker_peak_observations": timing["worker_count"],
                    "unknown_proposals": result["unknown_positive_proposals_requiring_review"]})
    fields = ["method", "mode", "precision", "recall", "f1", "f1_points_vs_baseline", "matching_median_seconds",
        "matching_time_reduction_percent", "worker_peak_median_mib", "worker_peak_observations", "unknown_proposals"]
    (output / "results.csv").write_text(csv_text(rows, fields), encoding="utf-8")
    detail_fields = ["method", "table_pair", "split", "source_index", "source_header", "target_index", "target_header",
        "label", "score", "returned", "predicted", "confirmed"]
    for name, values in (("errors.csv", errors), ("unknown-proposals.csv", unknown)):
        (output / name).write_text(csv_text(values, detail_fields), encoding="utf-8")
    headings = ["Method", "Mode", "Precision", "Recall", "F1", "F1 points vs baseline", "Matching seconds",
        "Time reduction %", "Worker peak MiB", "Unknown proposals"]
    def number(value, digits=3):
        return "N/A" if value is None else f"{value:.{digits}f}"
    display = [[r["method"], r["mode"], number(r["precision"]), number(r["recall"]), number(r["f1"]),
        number(r["f1_points_vs_baseline"], 2), number(r["matching_median_seconds"], 6),
        number(r["matching_time_reduction_percent"], 2), number(r["worker_peak_median_mib"], 2), str(r["unknown_proposals"])] for r in rows]
    population = report["evaluated"]
    intro = (f"Split: {report['split']}. Purpose: {report['purpose']}. "
        f"Evaluated table pairs: {population['table_pairs']}; labeled pairs: {population['labeled_pairs']}; "
        f"excluded: {len(report['excluded_pairs'])}. Shared first {report['sample_rows']} rows per table. "
        f"Baseline: {report['baseline']}. Positive time reduction means faster; negative means slower.")
    md = "# Docify and external matching configurations\n\n" + intro + "\n\n"
    md += "| " + " | ".join(headings) + " |\n| " + " | ".join("---" for _ in headings) + " |\n"
    md += "\n".join("| " + " | ".join(row) + " |" for row in display) + "\n\n"
    md += "\n".join("- " + note for note in report["notes"]) + "\n"
    (output / "report.md").write_text(md, encoding="utf-8")
    esc = html.escape
    table = "<table><thead><tr>" + "".join("<th>" + esc(h) + "</th>" for h in headings) + "</tr></thead><tbody>"
    table += "".join("<tr>" + "".join("<td>" + esc(v) + "</td>" for v in row) + "</tr>" for row in display) + "</tbody></table>"
    document = ('<!doctype html><html><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" '
        'content="default-src \'none\'; style-src \'unsafe-inline\'"><title>Docify external comparison</title>'
        '<style>body{font:16px system-ui;margin:2rem;line-height:1.5}table{border-collapse:collapse}td,th{padding:.6rem;border:1px solid #bbb;text-align:left}</style>'
        '</head><body><h1>Docify and external matching configurations</h1><p>' + esc(intro) + '</p>' + table + '<ul>' +
        "".join("<li>" + esc(n) + "</li>" for n in report["notes"]) + '</ul></body></html>')
    (output / "report.html").write_text(document, encoding="utf-8")
