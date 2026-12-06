"""Sealed, sequential cold-process comparisons of the shared import workflow."""
from __future__ import annotations

import html
import os
from pathlib import Path
import random
import subprocess
import sys
import time

from . import __version__
from .benchmark_support import csv_text, distribution, environment, file_sha, read_json, write_json
from .evaluation import ratio
from .external_resources import package_identity, verify_resources
from .import_corpus import load_import_manifest
from .import_matching import COMA_METHOD, PROFILE_POLICY, RULE_METHOD
from .matching_model import digest
from .wdc_experiments import load_benchmark_model, model_kind

BUILTINS = (RULE_METHOD, "docify-profile", COMA_METHOD, COMA_METHOD+"-profile")
NOTES = [
    "Both matchers run inside the same Docify parse, preview, validation, comparison and import workflow. This is a matcher substitution experiment, not a comparison of two standalone import products.",
    "Corpus kind/provenance are declared in the manifest. The bundled generator creates synthetic tasks with disjoint domain-family splits and independent target examples; it is not a reproduction of Valentine's published datasets or independent real-world generalization.",
    "The one-to-one import resolver is separate from the existing many-to-many WDC experiment. All source fields, including skips, count toward correction metrics.",
    "Labels are parsed only after unassisted inference and preview. Reviewed results use an explicit oracle simulation; corrections are counts, never measured human time or automatic matching success.",
    "Matching uses identical first-N reference/source rows and 160-character cells. Target schema has no aliases. Both refinements use the same supplied types and conversion functions.",
    "Machine pipeline times exclude human review, truth auditing, benchmark data generation and database seeding. Cold worker wall time includes startup and audits. All timing is whole-split; per-case details are retained.",
    "Worker peak RSS covers the complete Python workflow, excluding MongoDB server memory. This memory boundary differs from a matching-only benchmark.",
    "Automatic errors are scored, not removed from denominators. Oracle-reviewed correctness is a shared workflow invariant, not evidence that one matcher is better.",
    "Generated holdout follows the same synthetic design; externally supplied provenance and labels require independent review. Development outcomes can inform improvements; final settings and code must be frozen before holdout evaluation.",
    "Database stages separate comparison, destination validation, uniqueness validation, journal and guarded importer. The guarded importer includes mandatory rechecks; its nested breakdown is not added to the parent stage a second time. Batch mode changes the grouping of identical MongoDB conflict queries, not validation or concurrency guarantees.",
]


def code_identity():
    root = Path(__file__).parent
    return {p.name: file_sha(p) for p in sorted(root.glob("*.py"))}


def verify_method(method):
    if method.get("model"):
        spec = method["model"]
        model = load_benchmark_model(Path(spec["path"]))
        if model.sha256 != spec["definition_sha256"] or file_sha(spec["path"]) != spec["file_sha256"]:
            raise ValueError("Import benchmark model changed")


def make_plan(manifest_path, *, resources=None, model_paths=(), methods=BUILTINS, sizes=(), split="development",
              sample_rows=20, backend="offline", batch_size=500, unique_check_mode="row-wise"):
    manifest_path = Path(manifest_path).resolve()
    manifest, sha = load_import_manifest(manifest_path)
    if split not in {"development", "holdout"} or backend not in {"offline", "mongodb"}:
        raise ValueError("Invalid import split or backend")
    if type(sample_rows) is not int or not 1 <= sample_rows <= 1000:
        raise ValueError("Sample rows must be in 1..1000")
    if type(batch_size) is not int or not 1 <= batch_size <= 500:
        raise ValueError("Shared reviewed import batch size must be in 1..500")
    if unique_check_mode not in {"row-wise", "batched"}:
        raise ValueError("Unique check mode must be row-wise or batched")
    if not methods and not model_paths or len(set(methods)) != len(methods) or not set(methods) <= set(BUILTINS):
        raise ValueError("Choose unique supported import methods")
    cases = [c for c in manifest.cases if c.split == split and (not sizes or c.records in sizes)]
    if not cases or sizes and set(sizes) != {c.records for c in cases}:
        raise ValueError("Requested import sizes are unavailable in the selected split")
    specs = []
    for name in methods:
        refine = name.endswith("-profile") or name == "docify-profile"
        base = RULE_METHOD if name.startswith("docify-") else COMA_METHOD
        specs.append({"name": name, "base": base, "profile_refinement": refine,
            "threshold": PROFILE_POLICY["minimum_score"] if refine else .55 if base == RULE_METHOD else None})
    for path in model_paths:
        path = Path(path).resolve(); model = load_benchmark_model(path)
        kind = model_kind(model)
        if model.format == "docify.semantic-pair-matcher":
            raise ValueError("Import comparison v1 supports portable classical/text/measurement models; use the existing external benchmark for semantic models")
        if model.format == "docify.measurement-pair-matcher" and model.definition.sample_rows != sample_rows:
            raise ValueError("Shared import sample size must match the frozen measurement model")
        prior_hashes = {h for identity in (*model.definition.train, *model.definition.development)
            for h in (identity.source_sha256, identity.schema_sha256)}
        if any(c.source.sha256 in prior_hashes or c.reference.sha256 in prior_hashes for c in cases):
            raise ValueError("Import inputs overlap frozen model training or development tables")
        specs.append({"name": kind, "base": kind, "profile_refinement": False, "threshold": model.definition.threshold,
            "model": {"path": str(path), "file_sha256": file_sha(path), "definition_sha256": model.sha256}})
    if len(specs) > 12 or len({m["name"] for m in specs}) != len(specs):
        raise ValueError("Use at most twelve uniquely named import configurations")
    needs_external = any(m["base"] == COMA_METHOD for m in specs)
    if needs_external and resources is None:
        raise ValueError("COMA import comparison needs --resources from prepare-external")
    resource_sha = verify_resources(resources) if needs_external else None
    return {"format": "docify.import-comparison-plan", "format_version": 1, "docify_version": __version__,
        "manifest": str(manifest_path), "manifest_sha256": sha, "split": split, "backend": backend,
        "data_kind": manifest.data_kind, "provenance": manifest.provenance,
        "cases": [c.id for c in cases], "source_groups": sorted({c.source_group for c in cases}),
        "sizes": sorted({c.records for c in cases}), "sample_rows": sample_rows, "batch_size": batch_size, "unique_check_mode": unique_check_mode,
        "resources": str(Path(resources).resolve()) if needs_external else None, "resources_sha256": resource_sha,
        "external_package": package_identity() if needs_external else None,
        "methods": specs, "profile_policy": PROFILE_POLICY, "implementation": code_identity(), "notes": NOTES}


def summarize_trials(plan, trials):
    methods = {}
    for spec in plan["methods"]:
        own = [t for t in trials if t["method"] == spec["name"]]
        first = own[0]["cases"]
        mapping = [c["mapping"] for c in first]
        tp, fp, fn = (sum(m[k] for m in mapping) for k in ("true_positive", "false_positive", "false_negative"))
        metrics = {"fields": sum(m["fields_checked_by_oracle"] for m in mapping),
            "corrections": sum(m["mapping_corrections"] for m in mapping), "true_positive": tp, "false_positive": fp, "false_negative": fn,
            "precision": ratio(tp, tp+fp), "recall": ratio(tp, tp+fn), "f1": ratio(2*tp, 2*tp+fp+fn),
            "exact_mapping_cases": sum(m["exact_mapping"] for m in mapping), "cases": len(first)}
        for rank in (1, 3):
            key = f"positive_recall_at_{rank}"
            metrics[key] = ratio(sum(m[key]["numerator"] for m in mapping), sum(m[key]["denominator"] for m in mapping))
        groups = {}
        for case in first:
            key = case["variant"]
            group = groups.setdefault(key, {"cases": 0, "fields": 0, "corrections": 0})
            group["cases"] += 1; group["fields"] += case["mapping"]["fields_checked_by_oracle"]
            group["corrections"] += case["mapping"]["mapping_corrections"]
        by_size = {}
        for size in plan["sizes"]:
            sized = [c for c in first if c["records"] == size]
            by_size[str(size)] = {"cases": len(sized), "corrections": sum(c["mapping"]["mapping_corrections"] for c in sized),
                "exact_mappings": sum(c["mapping"]["exact_mapping"] for c in sized),
                "database_verified_cases": sum(c["mongodb"] is not None and c["mongodb"]["arms"]["reviewed"]["facts"]["correct"] for c in sized),
                "reviewed_machine_pipeline_seconds": distribution([sum(c["timing"]["reviewed_machine_pipeline_seconds"]
                    for c in t["cases"] if c["records"] == size) for t in own])}
        timing_keys = first[0]["timing"]
        timing = {k: distribution([sum(c["timing"][k] for c in t["cases"]) for t in own]) for k in timing_keys}
        timing["cold_worker_wall_seconds"] = distribution([t["worker_wall_seconds"] for t in own])
        automatic = {k: sum(c["automatic"][k] for c in first) for k in ("mismatched_rows", "unsafe_acceptances", "incorrect_accepted_documents")}
        methods[spec["name"]] = {"mapping": metrics, "by_variant": groups, "by_size": by_size, "automatic": automatic,
            "automatic_projected_correct_cases": sum(c["projected_states"]["automatic"]["correct"] for c in first),
            "reviewed_projected_correct_cases": sum(c["projected_states"]["reviewed"]["correct"] for c in first),
            "database_verified_cases": sum(c["mongodb"] is not None and c["mongodb"]["arms"]["reviewed"]["facts"]["correct"] for c in first),
            "database_automatic_correct_cases": sum(c["mongodb"] is not None and c["mongodb"]["arms"]["automatic"]["facts"]["correct"] for c in first),
            "timing": timing, "worker_peak_rss_bytes": distribution([t["memory"]["sampled_worker_peak_rss_bytes"] for t in own]),
            "trial_count": len(own)}
        for label, key in (("database_stage_seconds", "stage_seconds"), ("guarded_import_stage_seconds", "guarded_stage_seconds")):
            stage_keys = sorted({k for t in own for c in t["cases"] if c["mongodb"] for k in c["mongodb"]["arms"]["reviewed"]["write_report"].get(key, {})})
            methods[spec["name"]][label] = {k: distribution([sum(c["mongodb"]["arms"]["reviewed"]["write_report"][key][k]
                for c in t["cases"] if c["mongodb"]) for t in own]) for k in stage_keys}
    baseline = methods.get(COMA_METHOD)
    native = methods.get(RULE_METHOD)
    for name, own in methods.items():
        own["relative_to_coma"] = None
        if baseline:
            def match_time(item):
                # Use the median of per-trial SUMS, not a sum of medians.
                return distribution([sum(c["timing"]["matching_seconds"]+c["timing"]["resolution_seconds"] for c in t["cases"])
                    for t in trials if t["method"] == item])["median"]
            a, b = match_time(name), match_time(COMA_METHOD)
            memory_a, memory_b = own["worker_peak_rss_bytes"]["median"], baseline["worker_peak_rss_bytes"]["median"]
            own["relative_to_coma"] = {"matching_and_selection_time_reduction_percent": 100*(1-a/b) if b else None,
                "worker_memory_reduction_percent": 100*(1-memory_a/memory_b) if memory_b else None,
                "f1_difference_percentage_points": 100*(own["mapping"]["f1"]["value"]-baseline["mapping"]["f1"]["value"])
                    if own["mapping"]["f1"]["value"] is not None and baseline["mapping"]["f1"]["value"] is not None else None,
                "correction_difference": own["mapping"]["corrections"]-baseline["mapping"]["corrections"]}
        own["correction_reduction_vs_native_docify_percent"] = (100*(1-own["mapping"]["corrections"]/native["mapping"]["corrections"])
            if native and native["mapping"]["corrections"] else None)
        own["timing"]["matching_and_selection_seconds"] = distribution([
            sum(c["timing"]["matching_seconds"]+c["timing"]["resolution_seconds"] for c in t["cases"])
            for t in trials if t["method"] == name])
    return methods


def write_reports(output, summary):
    rows = []
    for name, item in summary["methods"].items():
        m = item["mapping"]
        rows.append({"method": name, "f1": m["f1"]["value"], "mapping_corrections": m["corrections"],
            "fields": m["fields"], "exact_mapping_cases": m["exact_mapping_cases"], "cases": m["cases"],
            "automatic_mismatched_rows": item["automatic"]["mismatched_rows"],
            "matching_seconds": item["timing"]["matching_seconds"]["median"],
            "resolution_seconds": item["timing"]["resolution_seconds"]["median"],
            "reviewed_machine_seconds": item["timing"]["reviewed_machine_pipeline_seconds"]["median"],
            "worker_peak_mib": item["worker_peak_rss_bytes"]["median"]/(1024**2),
            "database_verified_cases": item["database_verified_cases"],
            "matching_and_selection_seconds": item["timing"]["matching_and_selection_seconds"]["median"],
            **(item["relative_to_coma"] or {}),
            "correction_reduction_vs_native_docify_percent": item["correction_reduction_vs_native_docify_percent"]})
    write_json(output/"summary.json", summary)
    fields = list(dict.fromkeys(key for row in rows for key in row))
    (output/"results.csv").write_text(csv_text(rows, fields), encoding="utf-8")
    headers = ["Configuration", "F1", "Mapping corrections", "Exact mappings", "Automatic row errors", "Match + selection seconds", "Worker MiB"]
    table = []
    for row in rows:
        table.append([row["method"], f'{row["f1"]:.3f}' if row["f1"] is not None else "n/a",
            f'{row["mapping_corrections"]}/{row["fields"]}', f'{row["exact_mapping_cases"]}/{row["cases"]}',
            str(row["automatic_mismatched_rows"]), f'{row["matching_and_selection_seconds"]:.6f}', f'{row["worker_peak_mib"]:.2f}'])
    context = (f'Split: {summary["split"]}. Data: {summary["data_kind"]}. Backend: {summary["backend"]}. Sizes: {summary["sizes"]}. '
        f'{summary["case_count"]} cases; {summary["source_groups"]} source groups. {summary["trials_per_method"]} cold trials per configuration. '
        + ("MongoDB reviewed facts and unchanged replay verified." if summary["backend"] == "mongodb" else
            "Offline preview and projected-state checks only. MongoDB import performance was not measured."))
    html_rows = "".join("<tr>"+"".join("<td>"+html.escape(cell)+"</td>" for cell in row)+"</tr>" for row in table)
    notes = "".join("<li>"+html.escape(note)+"</li>" for note in summary["notes"])
    scaling = '<h2>Input-size results</h2><p>Machine time excludes human review and benchmark seeding. Offline runs stop at validated previews; MongoDB runs also include comparison, destination checks, journal and acknowledged writes.</p>'
    scaling += '<table><tr><th>Configuration</th><th>Rows per source</th><th>Corrections</th><th>Exact mappings</th><th>Reviewed machine seconds</th><th>MongoDB verified cases</th></tr>'
    for name, own in summary["methods"].items():
        for size, group in own["by_size"].items():
            scaling += '<tr><td>'+html.escape(name)+'</td><td>'+html.escape(size)+'</td><td>'+str(group["corrections"])+'</td><td>'+f'{group["exact_mappings"]}/{group["cases"]}'+'</td><td>'+f'{group["reviewed_machine_pipeline_seconds"]["median"]:.6f}'+'</td><td>'+str(group["database_verified_cases"])+'</td></tr>'
    scaling += '</table>'
    compare = ""
    if COMA_METHOD in summary["methods"]:
        compare = '<h2>Compared with COMA</h2><p>Positive reductions mean less time or memory; negative values mean more. These are descriptive measurements, not significance claims.</p>'
        compare += '<table><tr><th>Configuration</th><th>F1 difference (points)</th><th>Matching + selection time reduction</th><th>Worker memory reduction</th></tr>'
        for name, own in summary["methods"].items():
            r = own["relative_to_coma"]
            def fmt(value, suffix=""): return f"{value:.2f}{suffix}" if value is not None else "n/a"
            compare += "<tr><td>"+html.escape(name)+"</td><td>"+fmt(r["f1_difference_percentage_points"])+"</td><td>"+fmt(r["matching_and_selection_time_reduction_percent"], "%")+"</td><td>"+fmt(r["worker_memory_reduction_percent"], "%")+"</td></tr>"
        compare += "</table>"
    report = ('<!doctype html><html lang="en"><meta charset="utf-8"><title>Docify reviewed import comparison</title>'
        '<style>body{font:16px system-ui;max-width:1300px;margin:32px auto;padding:0 20px;color:#172b40}table{border-collapse:collapse;width:100%}'
        'td,th{padding:12px;border-bottom:1px solid #bbc7d0;text-align:left}th{background:#eaf0f5}li{margin:10px 0}</style>'
        '<h1>Shared reviewed import workflow</h1><p>'+html.escape(context)+'</p><table><thead><tr>'+
        "".join("<th>"+h+"</th>" for h in headers)+"</tr></thead><tbody>"+html_rows+"</tbody></table>"
        '<p>F1 measures proposed field correspondences. Corrections include assignments, replacements and explicit skips. '
        'All fields are checked in the oracle review; these are not user clicks or seconds saved.</p>'+compare+scaling+'<h2>Interpretation</h2><ul>'+notes+"</ul></html>")
    stages = '<h2>Database phase timings</h2><p>Mode: '+html.escape(summary.get("unique_check_mode", "row-wise"))+'. Seconds are medians of whole-case-set totals. Guarded rechecks are a breakdown within guarded import, not additional elapsed time.</p><table><tr><th>Configuration</th><th>Scope</th><th>Phase</th><th>Seconds</th></tr>'
    stage_rows = []
    for name, own in summary["methods"].items():
        for scope in ("database_stage_seconds", "guarded_import_stage_seconds"):
            for phase, values in own.get(scope, {}).items():
                stage_rows.append({"method": name, "scope": scope, "phase": phase, "median_seconds": values["median"]})
                stages += '<tr><td>'+html.escape(name)+'</td><td>'+html.escape(scope)+'</td><td>'+html.escape(phase)+'</td><td>'+f'{values["median"]:.6f}'+'</td></tr>'
    stages += '</table>'
    report = report.replace('<h2>Interpretation</h2>', stages+'<h2>Interpretation</h2>')
    if stage_rows: (output/"database-stages.csv").write_text(csv_text(stage_rows, list(stage_rows[0])), encoding="utf-8")
    (output/"report.html").write_text(report, encoding="utf-8")
    md = "# Shared reviewed import workflow\n\n"+context+"\n\n|"+"|".join(headers)+"|\n|"+"|".join("---" for _ in headers)+"|\n"
    md += "".join("|"+"|".join(row)+"|\n" for row in table)
    md += "\n"+"\n".join("- "+note for note in summary["notes"])+"\n"
    (output/"report.md").write_text(md, encoding="utf-8")


def benchmark_imports(manifest_path, *, output, resources=None, model_paths=(), methods=BUILTINS, sizes=(),
                      split="development", sample_rows=20, backend="offline", batch_size=500, trials=3,
                      worker_timeout=1800, order_seed=42, confirm_writes=False, protocol_path=None, unique_check_mode="row-wise"):
    output = Path(output)
    if output.exists(): raise ValueError("Import benchmark output is never overwritten")
    for value, low, high in ((trials, 1, 10), (worker_timeout, 10, 7200), (order_seed, 0, 2**31-1)):
        if type(value) is not int or not low <= value <= high: raise ValueError("Invalid import trial settings")
    if backend == "mongodb" and not confirm_writes:
        raise ValueError("Use --confirm-benchmark-writes for generated owned import benchmark collections")
    plan = make_plan(manifest_path, resources=resources, model_paths=model_paths, methods=methods, sizes=sizes,
        split=split, sample_rows=sample_rows, backend=backend, batch_size=batch_size, unique_check_mode=unique_check_mode)
    if backend == "mongodb":
        from .workload_mongo import benchmark_client
        with benchmark_client(): pass
    if split == "holdout":
        if protocol_path is None: raise ValueError("Holdout requires a frozen import protocol from freeze-import-comparison")
        protocol = read_json(protocol_path)
        definition = protocol.get("definition", {})
        if protocol.get("sha256") != digest(definition) or definition.get("plan") != plan:
            raise ValueError("Frozen import protocol does not match inputs, methods, backend or code")
        if definition.get("trials") != trials:
            raise ValueError("Holdout trials differ from the frozen import protocol")
        # A one-use local release marker. Hashes detect accidental mutation;
        # they do not authenticate labels or prevent a person copying a corpus.
        marker = Path(protocol_path).parent / "evaluation-claim.json"
        with marker.open("x", encoding="utf-8") as handle:
            import json
            json.dump({"protocol_sha256": protocol["sha256"], "output": str(output.resolve())}, handle)
    elif protocol_path is not None:
        raise ValueError("A frozen import protocol is only used for holdout")
    host = environment()
    output.mkdir(parents=True, mode=0o700); (output/"workers").mkdir()
    plan_sha = digest(plan)
    write_json(output/"plan.json", {"definition": plan, "sha256": plan_sha})
    write_json(output/"run-state.json", {"status": "running", "plan_sha256": plan_sha})
    schedule = [(m["name"], n) for m in plan["methods"] for n in range(1, trials+1)]
    random.Random(order_seed).shuffle(schedule)
    write_json(output/"settings.json", {"trials": trials, "order_seed": order_seed, "schedule": schedule, "worker_timeout": worker_timeout})
    responses, checks, server_identity = [], {}, None
    started = time.perf_counter()
    try:
        for method, number in schedule:
            label = f"{method}-trial-{number:02d}"
            folder = output/"workers"/label; folder.mkdir()
            request = {"plan": plan, "plan_sha256": plan_sha, "method": method, "trial": number,
                "journal_directory": str((folder/"journal").resolve())}
            write_json(folder/"request.json", request)
            print(f"Import comparison: {label}; {len(plan['cases'])} cases; input sizes {plan['sizes']}; {backend}", file=sys.stderr, flush=True)
            before = time.perf_counter()
            with (folder/"worker.log").open("w", encoding="utf-8") as log:
                try:
                    proc = subprocess.run([sys.executable, "-m", "docify.import_worker", "--request", str((folder/"request.json").resolve()),
                        "--response", str((folder/"response.json").resolve())], stdout=log, stderr=subprocess.STDOUT, timeout=worker_timeout,
                        env={**os.environ, "ORT_DISABLE_TELEMETRY": "1", "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"})
                except subprocess.TimeoutExpired as error:
                    raise ValueError(f"Import worker timed out: {label}; inspect its log and any recorded owned namespace") from error
            if proc.returncode: raise ValueError(f"Import trial failed: inspect {folder/'worker.log'}")
            response = read_json(folder/"response.json", 64*1024*1024)
            if response.get("format") != "docify.import-trial" or response.get("plan_sha256") != plan_sha or response.get("method") != method or response.get("trial") != number:
                raise ValueError("Import worker identity differs from the sealed plan")
            if [c["case"] for c in response["cases"]] != plan["cases"]:
                raise ValueError("Import worker case inventory changed")
            if backend == "mongodb":
                for case in response["cases"]:
                    observed = case["mongodb"]["server"]
                    if server_identity is not None and observed != server_identity:
                        raise ValueError("MongoDB version changed across import trials")
                    server_identity = observed
            checksum = response["outcomes_sha256"]
            if method in checks and checks[method] != checksum:
                raise ValueError("Import predictions or business outcomes changed across repeated trials")
            checks[method] = checksum
            response["worker_wall_seconds"] = time.perf_counter()-before
            responses.append(response)
            write_json(output/"progress.json", {"completed": len(responses), "total": len(schedule)})
        if code_identity() != plan["implementation"] or load_import_manifest(Path(manifest_path))[1] != plan["manifest_sha256"]:
            raise ValueError("Import code or corpus changed before publishing results")
        summary = {"format": "docify.import-comparison", "format_version": 1, "docify_version": __version__,
            "plan_sha256": plan_sha, "split": split, "backend": backend, "sizes": plan["sizes"], "case_count": len(plan["cases"]),
            "data_kind": plan["data_kind"], "provenance": plan["provenance"], "unique_check_mode": plan["unique_check_mode"],
            "source_groups": len(plan["source_groups"]), "trials_per_method": trials,
            "methods": summarize_trials(plan, responses), "environment": host, "total_seconds": time.perf_counter()-started,
            "notes": NOTES, "trials": responses}
        write_reports(output, summary)
        write_json(output/"run-state.json", {"status": "complete", "plan_sha256": plan_sha, "summary_sha256": file_sha(output/"summary.json")})
        return summary
    except BaseException as error:
        write_json(output/"run-state.json", {"status": "failed", "completed_trials": len(responses), "error_type": type(error).__name__,
            "note": "Inspect worker logs. An interrupted MongoDB worker may leave its generated docify_bench_import_* namespace; no other database is a cleanup target."})
        raise


def freeze_import_comparison(manifest_path, *, development_run, output, trials=3, backend=None):
    """Pin all algorithms and inputs before holdout annotations are consumed."""
    output = Path(output)
    if output.exists(): raise ValueError("Frozen import protocol output already exists")
    development_run = Path(development_run)
    state = read_json(development_run/"run-state.json")
    summary = read_json(development_run/"summary.json", 64*1024*1024)
    payload = read_json(development_run/"plan.json")
    plan = payload.get("definition", {})
    if (state.get("status") != "complete" or state.get("summary_sha256") != file_sha(development_run/"summary.json")
            or payload.get("sha256") != digest(plan) or summary.get("plan_sha256") != payload.get("sha256")
            or plan.get("split") != "development" or code_identity() != plan.get("implementation")):
        raise ValueError("Freeze requires a complete unchanged development run from this implementation")
    manifest, sha = load_import_manifest(Path(manifest_path))
    if sha != plan["manifest_sha256"] or str(Path(manifest_path).resolve()) != plan["manifest"]:
        raise ValueError("Freeze corpus differs from development")
    if type(trials) is not int or not 1 <= trials <= 10:
        raise ValueError("Frozen import trial count must be in 1..10")
    holdout = {**plan, "split": "holdout", "backend": backend or plan["backend"],
        "cases": [c.id for c in manifest.cases if c.split == "holdout" and c.records in plan["sizes"]],
        "source_groups": sorted({c.source_group for c in manifest.cases if c.split == "holdout" and c.records in plan["sizes"]})}
    if not holdout["cases"] or holdout["backend"] not in {"offline", "mongodb"}:
        raise ValueError("Invalid or empty import holdout plan")
    for method in plan["methods"]: verify_method(method)
    definition = {"format": "docify.import-protocol", "format_version": 1, "plan": holdout, "trials": trials,
        "development_summary_sha256": state["summary_sha256"], "annotations_parsed": False,
        "scope": "One-use source-family transfer evaluation. Generated corpora remain synthetic; source provenance and annotations require external review. Hashes are not author authentication."}
    payload = {"definition": definition, "sha256": digest(definition)}
    output.mkdir(parents=True, mode=0o700)
    write_json(output/"protocol.json", payload)
    return payload
