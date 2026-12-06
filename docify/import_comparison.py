"""Read-only before/after comparison of identical sealed import experiments."""
from pathlib import Path
import html

from .benchmark_support import csv_text, file_sha, read_json, write_json
from .matching_model import digest


def compare_import_runs(baseline_run, candidate_run, *, output):
    output = Path(output)
    if output.exists(): raise ValueError("Import comparison output already exists")
    def load(root):
        root = Path(root); state = read_json(root/"run-state.json")
        summary = read_json(root/"summary.json", 64*1024*1024); payload = read_json(root/"plan.json")
        if state.get("status") != "complete" or state.get("summary_sha256") != file_sha(root/"summary.json") or payload.get("sha256") != digest(payload["definition"]) or summary.get("plan_sha256") != payload["sha256"]:
            raise ValueError("Compare requires complete unchanged sealed import reports")
        if summary.get("backend") != "mongodb" or summary.get("format") != "docify.import-comparison":
            raise ValueError("Compare requires actual MongoDB import measurements")
        return root, payload["definition"], summary
    aroot, aplan, a = load(baseline_run); broot, bplan, b = load(candidate_run)
    if aplan.get("unique_check_mode") != "row-wise" or bplan.get("unique_check_mode") != "batched":
        raise ValueError("Compare the row-wise baseline with the batched candidate")
    if {k: v for k, v in aplan.items() if k != "unique_check_mode"} != {k: v for k, v in bplan.items() if k != "unique_check_mode"}:
        raise ValueError("Inputs, code, models, samples and policies must match; only unique-check mode may differ")
    if a["trials_per_method"] != b["trials_per_method"] or set(a["methods"]) != set(b["methods"]):
        raise ValueError("Import comparison repetition or method inventory differs")
    methods = {}
    for name, before in a["methods"].items():
        after = b["methods"][name]
        for key in ("mapping", "automatic", "database_verified_cases", "database_automatic_correct_cases"):
            if before[key] != after[key]: raise ValueError("Import optimization changed observed correctness")
        if before["database_verified_cases"] != a["case_count"]: raise ValueError("Reviewed business facts did not pass every case")
        if {t["outcomes_sha256"] for t in a["trials"] if t["method"] == name} != {t["outcomes_sha256"] for t in b["trials"] if t["method"] == name}:
            raise ValueError("Import optimization changed unassisted outcomes")
        for summary in (a, b):
            for trial in summary["trials"]:
                if trial["method"] != name: continue
                for case in trial["cases"]:
                    for arm in case["mongodb"]["arms"].values():
                        if arm["replay_write_report"]["attempted"] != 0:
                            raise ValueError("Import optimization did not preserve no-write replay")
        x, y = (m["timing"]["reviewed_machine_pipeline_seconds"]["median"] for m in (before, after))
        methods[name] = {"baseline_machine_seconds": x, "candidate_machine_seconds": y,
            "machine_time_reduction_percent": 100*(1-y/x) if x else None,
            "baseline_peak_mib": before["worker_peak_rss_bytes"]["median"]/1048576,
            "candidate_peak_mib": after["worker_peak_rss_bytes"]["median"]/1048576,
            "mapping_corrections": after["mapping"]["corrections"], "verified_cases": after["database_verified_cases"],
            "by_size": {size: {"baseline_seconds": v["reviewed_machine_pipeline_seconds"]["median"],
                "candidate_seconds": after["by_size"][size]["reviewed_machine_pipeline_seconds"]["median"],
                "time_reduction_percent": 100*(1-after["by_size"][size]["reviewed_machine_pipeline_seconds"]["median"]/v["reviewed_machine_pipeline_seconds"]["median"])} for size, v in before["by_size"].items()}}
    result = {"format": "docify.import-optimization-comparison", "baseline_summary_sha256": file_sha(aroot/"summary.json"),
        "candidate_summary_sha256": file_sha(broot/"summary.json"), "cases": a["case_count"], "trials_per_method": a["trials_per_method"],
        "methods": methods, "note": "Same implementation and matcher inputs, changed unique-check grouping only. Descriptive median reductions; not significance evidence or a model-specific database optimization. Human review and MongoDB server memory remain excluded."}
    output.mkdir(parents=True, mode=0o700); write_json(output/"summary.json", result)
    rows = [{"method": name, "size": size, **v} for name, own in methods.items() for size, v in own["by_size"].items()]
    (output/"results.csv").write_text(csv_text(rows, list(rows[0])), encoding="utf-8")
    body = '<h1>Shared import optimization</h1><p>'+html.escape(result["note"])+'</p><table><tr>'+''.join('<th>'+html.escape(k)+'</th>' for k in rows[0])+'</tr>'
    for row in rows: body += '<tr>'+''.join('<td>'+html.escape(f'{v:.4f}' if isinstance(v, float) else str(v))+'</td>' for v in row.values())+'</tr>'
    (output/"report.html").write_text('<!doctype html><meta charset="utf-8"><title>Docify import optimization</title><style>body{font:16px system-ui;margin:30px}td,th{padding:10px;border-bottom:1px solid #ccd}</style>'+body+'</table>', encoding="utf-8")
    return result
