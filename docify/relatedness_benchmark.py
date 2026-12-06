"""Sealed cold-process scenario comparison; shared views and complete labels."""
from __future__ import annotations

import argparse
import hashlib
import html
import os
from pathlib import Path
import random
import subprocess
import sys
import time
import traceback

from .benchmark_support import RssSampler, csv_text, distribution, environment, file_sha, read_json, write_json
from .evaluation import Artifact, artifact_bytes, ratio, strict_json
from .external_matching import external_scores, prediction_rows, summarize
from .external_resources import configure_offline_nltk, package_identity, verify_resources
from .import_corpus import csv_bytes
from .import_matching import COMA_METHOD
from .import_runner import code_identity, verify_method
from .matching_model import digest
from .models import FieldSpec, TargetSchema
from .relatedness_corpus import SCENARIOS, common_table, load_relatedness
from .wdc_data import PairCase, PairData, column_profiles
from .wdc_experiments import load_benchmark_model, model_kind, score_benchmark_model

NOTES = [
    "New synthetic Valentine-inspired fixtures, not a reproduction of the published Valentine benchmark.",
    "Four relatedness scenarios are stratified independently of flat/nested representation and header noise. Domain families stay in one split.",
    "Both methods receive identical first-N rows, named scalar paths, canonical atomic array cells and 160-character clipping. Arrays are not exploded into rows or Cartesian products.",
    "Discovery uses native many-to-many proposals and frozen thresholds; the one-to-one import resolver is not used here. Recall@GT ranks all native returned column pairs with deterministic index tie breaks.",
    "Column correspondence is evaluated, not entity resolution or execution of semantic row joins. A matched column does not authorize consolidation or database writes.",
    "All candidate pairs have explicit synthetic labels. Annotations are parsed only after unassisted scoring. Repetitions do not multiply accuracy denominators.",
    "Matching time excludes model setup, common-view parsing and truth auditing; all are included in cold worker wall time. Peak RSS covers the Python worker, including native libraries.",
    "Development findings can guide changes. Freeze code, models, samples and policies before one-use synthetic source-family holdout; independently reviewed real data is still needed for broader claims.",
]


def make_relatedness_plan(manifest_path, *, resources, model_paths=(), sample_rows=20, split="development"):
    path = Path(manifest_path).resolve(); manifest, sha = load_relatedness(path)
    if type(sample_rows) is not int or not 1 <= sample_rows <= 1000 or split not in {"development", "holdout"}:
        raise ValueError("Invalid relatedness sample window or split")
    methods = [{"name": COMA_METHOD, "model": None, "threshold": None}]
    for p in model_paths:
        p = Path(p).resolve(); m = load_benchmark_model(p)
        if m.format == "docify.semantic-pair-matcher": raise ValueError("Use portable classical, lexical or measurement models for this final comparison")
        if m.format == "docify.measurement-pair-matcher" and m.definition.sample_rows != sample_rows:
            raise ValueError("Measurement model and shared sample window must match")
        identities = {h for i in (*m.definition.train, *m.definition.development) for h in (i.source_sha256, i.schema_sha256)}
        if any(c.source.sha256 in identities or c.target.sha256 in identities for c in manifest.cases):
            raise ValueError("Relatedness inputs overlap frozen model fitting data")
        methods.append({"name": model_kind(m), "threshold": m.definition.threshold,
            "model": {"path": str(p), "file_sha256": file_sha(p), "definition_sha256": m.sha256}})
    if len(methods) < 2 or len(methods) > 8 or len({m["name"] for m in methods}) != len(methods):
        raise ValueError("Add one to seven uniquely named frozen Docify models")
    cases = [c for c in manifest.cases if c.split == split]
    if not cases or {c.scenario for c in cases} != set(SCENARIOS): raise ValueError("Selected split must cover all four relatedness scenarios")
    return {"format": "docify.relatedness-plan", "manifest": str(path), "manifest_sha256": sha,
        "split": split, "cases": [c.id for c in cases], "source_groups": sorted({c.source_group for c in cases}),
        "sample_rows": sample_rows, "maximum_value_characters": 160, "methods": methods,
        "resources": str(Path(resources).resolve()), "resources_sha256": verify_resources(resources),
        "external_package": package_identity(), "implementation": code_identity(), "notes": NOTES}


def execute_relatedness(request):
    plan = request["plan"]
    if digest(plan) != request["plan_sha256"] or code_identity() != plan["implementation"]:
        raise ValueError("Relatedness plan or code identity changed")
    manifest_path = Path(plan["manifest"]); manifest, sha = load_relatedness(manifest_path)
    if sha != plan["manifest_sha256"]: raise ValueError("Relatedness corpus changed")
    spec = next(m for m in plan["methods"] if m["name"] == request["method"])
    verify_method(spec)
    start = time.perf_counter()
    if spec["name"] == COMA_METHOD:
        if verify_resources(plan["resources"]) != plan["resources_sha256"] or package_identity() != plan["external_package"]:
            raise ValueError("Valentine resources changed")
        configure_offline_nltk(plan["resources"])
        import pandas
        import valentine.algorithms
        model = None
    else: model = load_benchmark_model(Path(spec["model"]["path"]))
    setup = time.perf_counter()-start; results = []
    for case in manifest.cases:
        if case.id not in plan["cases"]: continue
        print("Relatedness case: "+case.id, file=sys.stderr, flush=True)
        start = time.perf_counter()
        left, rows, nleft = common_table(case.source.path, artifact_bytes(manifest_path.parent, case.source, 10*1024*1024), plan["sample_rows"])
        right, targets, nright = common_table(case.target.path, artifact_bytes(manifest_path.parent, case.target, 10*1024*1024), plan["sample_rows"])
        if nleft != case.rows or nright != case.rows or not left or not right or len(left)*len(right) > 25000:
            raise ValueError("Relatedness input dimensions differ from its declared budget")
        entries = {"source.csv": csv_bytes(left, rows), "target.csv": csv_bytes(right, targets)}
        artifact = lambda name: Artifact(path=name, sha256=hashlib.sha256(entries[name]).hexdigest())
        profiles = column_profiles(right, targets)
        from .inference import normalize
        schemas = [TargetSchema(fields=[FieldSpec(name=normalize(h), aliases=[h], type=p["inferred_type"])]) for h, p in zip(right, profiles, strict=True)]
        pair = PairData(PairCase(table_name=case.id, split="development" if case.split == "development" else "test",
            source=artifact("source.csv"), target=artifact("target.csv"), labels=case.labels), left, right, column_profiles(left, rows), schemas, {}, len(rows)+len(targets))
        adapted = time.perf_counter()
        scores = (external_scores([pair], entries, COMA_METHOD, plan["resources"]) if model is None else score_benchmark_model([pair], entries, model))[case.id]
        scored = time.perf_counter()
        inference_sha = digest([[i, j, v] for (i, j), v in sorted(scores.items())])
        # Gold is unavailable until AFTER scoring has produced its identity.
        truth = strict_json(artifact_bytes(manifest_path.parent, case.labels, 10*1024*1024))
        if truth.get("source_headers") != left or truth.get("target_headers") != right:
            raise ValueError("Relatedness truth does not identify the parsed headers")
        positives = [tuple(p) for p in truth["positive_pairs"]]
        if not positives or len(set(positives)) != len(positives) or any(a not in left or b not in right for a, b in positives):
            raise ValueError("Invalid complete relatedness correspondences")
        pair.labels = {(i, j): int((a, b) in positives) for i, a in enumerate(left) for j, b in enumerate(right)}
        predictions = list(prediction_rows([pair], {case.id: scores}, method=spec["name"], threshold=spec["threshold"]))
        ranked = sorted(scores, key=lambda p: (-scores[p], p[0], p[1]))[:len(positives)]
        hits = sum(pair.labels.get(p) == 1 for p in ranked)
        results.append({"case": case.id, "source_group": case.source_group, "scenario": case.scenario,
            "representation": case.representation, "noise": case.noise, "rows_per_table": case.rows,
            "sampled_rows": [len(rows), len(targets)], "shared_view_sha256": digest({k: hashlib.sha256(v).hexdigest() for k, v in entries.items()}),
            "inference_sha256": inference_sha, "adapter_seconds": adapted-start, "matching_seconds": scored-adapted,
            "metrics": summarize(predictions), "recall_at_ground_truth": ratio(hits, len(positives)), "predictions": predictions})
    verify_method(spec)
    if load_relatedness(manifest_path)[1] != sha or code_identity() != plan["implementation"]:
        raise ValueError("Relatedness inputs or code changed during trial")
    if model is None and (verify_resources(plan["resources"]) != plan["resources_sha256"] or package_identity() != plan["external_package"]):
        raise ValueError("External dependencies changed during trial")
    return {"method": spec["name"], "trial": request["trial"], "plan_sha256": request["plan_sha256"],
        "setup_seconds": setup, "cases": results, "outcomes_sha256": digest([{k: c[k] for k in ("case", "inference_sha256", "metrics", "recall_at_ground_truth", "shared_view_sha256")} for c in results])}


def summarize_relatedness(plan, trials):
    result = {}
    for method in plan["methods"]:
        own = [t for t in trials if t["method"] == method["name"]]
        def group(predicate):
            first = [c for c in own[0]["cases"] if predicate(c)]
            metrics = summarize([p for c in first for p in c["predictions"]])
            metrics["recall_at_ground_truth"] = ratio(sum(c["recall_at_ground_truth"]["numerator"] for c in first), sum(c["recall_at_ground_truth"]["denominator"] for c in first))
            return {"cases": len(first), "quality": metrics, "matching_seconds": distribution([sum(c["matching_seconds"] for c in t["cases"] if predicate(c)) for t in own]),
                "adapter_seconds": distribution([sum(c["adapter_seconds"] for c in t["cases"] if predicate(c)) for t in own])}
        result[method["name"]] = {**group(lambda c: True), "by_scenario": {s: group(lambda c, s=s: c["scenario"] == s) for s in SCENARIOS},
            "by_representation": {s: group(lambda c, s=s: c["representation"] == s) for s in ("flat", "nested-json")},
            "by_noise": {s: group(lambda c, s=s: c["noise"] == s) for s in ("clean", "noisy")},
            "by_cell": {s+"/"+r+"/"+n: group(lambda c, s=s, r=r, n=n: (c["scenario"], c["representation"], c["noise"]) == (s, r, n))
                for s in SCENARIOS for r in ("flat", "nested-json") for n in ("clean", "noisy")},
            "worker_peak_rss_bytes": distribution([t["memory"]["sampled_worker_peak_rss_bytes"] for t in own]),
            "cold_worker_wall_seconds": distribution([t["worker_wall_seconds"] for t in own]), "trial_count": len(own)}
    base = result[COMA_METHOD]
    for value in result.values():
        value["relative_to_coma"] = {"matching_time_reduction_percent": 100*(1-value["matching_seconds"]["median"]/base["matching_seconds"]["median"]),
            "worker_memory_reduction_percent": 100*(1-value["worker_peak_rss_bytes"]["median"]/base["worker_peak_rss_bytes"]["median"]),
            "f1_difference_percentage_points": 100*(value["quality"]["f1"]["value"]-base["quality"]["f1"]["value"])}
    return result


def write_relatedness_reports(output, summary):
    rows = []
    for name, value in summary["methods"].items():
        for scope, item in [("overall", value), *value["by_scenario"].items(), *value["by_cell"].items()]:
            q = item["quality"]
            rows.append({"method": name, "scope": scope, "cases": item["cases"], "precision": q["precision"]["value"], "recall": q["recall"]["value"],
                "f1": q["f1"]["value"], "recall_at_ground_truth": q["recall_at_ground_truth"]["value"], "matching_seconds": item["matching_seconds"]["median"]})
    (output/"results.csv").write_text(csv_text(rows, list(rows[0])), encoding="utf-8")
    body = '<h1>Four relatedness scenarios</h1><p>Synthetic '+html.escape(summary["split"])+'. Medians across '+str(summary["trials_per_method"])+' cold trials. No MongoDB writes or semantic row joins.</p>'
    body += '<table><tr>'+''.join('<th>'+html.escape(k)+'</th>' for k in rows[0])+'</tr>'
    for row in rows: body += '<tr>'+''.join('<td>'+html.escape(f'{v:.6f}' if isinstance(v, float) else str(v))+'</td>' for v in row.values())+'</tr>'
    body += '</table><h2>Measurement limits</h2><ul>'+''.join('<li>'+html.escape(n)+'</li>' for n in NOTES)+'</ul>'
    (output/"report.html").write_text('<!doctype html><meta charset="utf-8"><title>Docify relatedness comparison</title><style>body{font:16px system-ui;max-width:1400px;margin:32px auto;padding:20px}table{border-collapse:collapse}td,th{padding:9px;border-bottom:1px solid #ccd}th{background:#eef}</style>'+body, encoding="utf-8")


def benchmark_relatedness(manifest_path, *, output, resources, model_paths, sample_rows=20, split="development", trials=3, worker_timeout=1800, protocol_path=None):
    output = Path(output)
    if output.exists(): raise ValueError("Relatedness results are never overwritten")
    if type(trials) is not int or not 1 <= trials <= 10 or type(worker_timeout) is not int or not 10 <= worker_timeout <= 7200:
        raise ValueError("Invalid relatedness repetition or timeout")
    plan = make_relatedness_plan(manifest_path, resources=resources, model_paths=model_paths, sample_rows=sample_rows, split=split)
    if split == "holdout":
        if protocol_path is None: raise ValueError("Relatedness holdout requires a frozen protocol")
        protocol_path = Path(protocol_path); payload = read_json(protocol_path); definition = payload.get("definition", {})
        if payload.get("sha256") != digest(definition) or definition.get("plan") != plan or definition.get("trials") != trials:
            raise ValueError("Relatedness holdout differs from the frozen protocol")
        # Exclusive creation prevents a second release, including after failure.
        with protocol_path.with_name("evaluation-claim.json").open("x") as handle:
            import json
            json.dump({"protocol_sha256": payload["sha256"], "output": str(output.resolve())}, handle)
    elif protocol_path is not None: raise ValueError("A relatedness protocol applies only to holdout")
    output.mkdir(parents=True, mode=0o700); (output/"workers").mkdir()
    sha = digest(plan); write_json(output/"plan.json", {"definition": plan, "sha256": sha})
    write_json(output/"run-state.json", {"status": "running"})
    schedule = [(m["name"], n) for m in plan["methods"] for n in range(1, trials+1)]
    random.Random(42).shuffle(schedule); responses = []; started = time.perf_counter()
    try:
        for name, trial in schedule:
            folder = output/"workers"/f"{name}-trial-{trial:02d}"; folder.mkdir()
            request = {"plan": plan, "plan_sha256": sha, "method": name, "trial": trial}
            write_json(folder/"request.json", request)
            print(f"Relatedness comparison: {name}-trial-{trial:02d}; {len(plan['cases'])} cases", file=sys.stderr, flush=True)
            before = time.perf_counter()
            with (folder/"worker.log").open("w") as log:
                proc = subprocess.run([sys.executable, "-m", "docify.relatedness_benchmark", "--request", str((folder/"request.json").resolve()), "--response", str((folder/"response.json").resolve())], stdout=log, stderr=subprocess.STDOUT, timeout=worker_timeout,
                    env={**os.environ, "ORT_DISABLE_TELEMETRY": "1", "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"})
            if proc.returncode: raise ValueError(f"Relatedness worker failed; inspect {folder/'worker.log'}")
            response = read_json(folder/"response.json", 64*1024*1024)
            if response.get("plan_sha256") != sha or response.get("method") != name or response.get("trial") != trial or [c["case"] for c in response["cases"]] != plan["cases"]:
                raise ValueError("Relatedness worker inventory differs from its sealed plan")
            response["worker_wall_seconds"] = time.perf_counter()-before
            if any(r["method"] == name and r["outcomes_sha256"] != response["outcomes_sha256"] for r in responses):
                raise ValueError("Relatedness outcomes changed across repetitions")
            if responses and [c["shared_view_sha256"] for c in response["cases"]] != [c["shared_view_sha256"] for c in responses[0]["cases"]]:
                raise ValueError("Relatedness matchers received different shared views")
            responses.append(response)
        if code_identity() != plan["implementation"] or load_relatedness(Path(manifest_path))[1] != plan["manifest_sha256"]:
            raise ValueError("Relatedness code or inputs changed before publication")
        summary = {"format": "docify.relatedness-report", "plan_sha256": sha, "split": split, "data_kind": "synthetic",
            "case_count": len(plan["cases"]), "trials_per_method": trials, "environment": environment(),
            "methods": summarize_relatedness(plan, responses), "notes": NOTES, "trials": responses, "total_seconds": time.perf_counter()-started}
        write_json(output/"summary.json", summary); write_relatedness_reports(output, summary)
        write_json(output/"run-state.json", {"status": "complete", "summary_sha256": file_sha(output/"summary.json")})
        return summary
    except BaseException:
        write_json(output/"run-state.json", {"status": "failed", "completed_trials": len(responses)})
        raise


def freeze_relatedness(manifest_path, *, development_run, output, trials=3):
    output = Path(output); run = Path(development_run)
    if output.exists(): raise ValueError("Relatedness protocol output already exists")
    payload = read_json(run/"plan.json"); state = read_json(run/"run-state.json"); plan = payload["definition"]
    if state.get("status") != "complete" or state.get("summary_sha256") != file_sha(run/"summary.json") or payload.get("sha256") != digest(plan) or plan["implementation"] != code_identity() or plan["split"] != "development":
        raise ValueError("Freeze requires a completed unchanged relatedness development run")
    candidate = make_relatedness_plan(manifest_path, resources=plan["resources"], model_paths=[m["model"]["path"] for m in plan["methods"] if m["model"]], sample_rows=plan["sample_rows"], split="holdout")
    allowed = {"split", "cases", "source_groups"}
    if {k: v for k, v in candidate.items() if k not in allowed} != {k: v for k, v in plan.items() if k not in allowed} or type(trials) is not int or not 1 <= trials <= 10:
        raise ValueError("Frozen relatedness corpus or trial count differs")
    if read_json(run/"summary.json", 64*1024*1024).get("plan_sha256") != payload["sha256"]:
        raise ValueError("Relatedness development summary differs from its plan")
    definition = {"format": "docify.relatedness-protocol", "plan": candidate, "trials": trials, "annotations_parsed": False,
        "development_summary_sha256": state["summary_sha256"]}
    result = {"definition": definition, "sha256": digest(definition)}
    output.mkdir(parents=True, mode=0o700); write_json(output/"protocol.json", result)
    return result


def main():
    parser = argparse.ArgumentParser(); parser.add_argument("--request", type=Path, required=True); parser.add_argument("--response", type=Path, required=True)
    args = parser.parse_args(); sampler = RssSampler()
    try:
        result = execute_relatedness(read_json(args.request)); result["memory"] = sampler.finish(); write_json(args.response, result)
    except BaseException:
        sampler.finish(); traceback.print_exc(); raise


if __name__ == "__main__": main()
