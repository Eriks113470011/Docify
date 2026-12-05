"""Sequential isolated experiments with frozen predictions and auditable reports."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import html
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from . import __version__
from .benchmark_analysis import analyze_data, load_predictions, table_html
from .benchmark_protocol import consume_release, model_inventory, verify_release
from .benchmark_support import MAX_REPORT_BYTES, csv_text, distribution, environment, file_sha, read_json, write_json
from .inference import METHODS
from .matching_model import digest
from .wdc_data import identity, load_wdc, overlaps
from .wdc_experiments import code_hashes

MODES = ("cold-process", "warm-session")


def source_hashes():
    return {**code_hashes(), **{name: hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()
        for name in ("benchmark_runner.py", "benchmark_worker.py", "benchmark_support.py", "benchmark_analysis.py", "benchmark_protocol.py")}}


def benchmark_suite(manifest_path, *, model_paths, output, split="development", encoder_path=None,
                    baseline="tfidf", repeats=5, warmups=1, modes=MODES, overlap_policy="error",
                    test_purpose=None, protocol_path=None, worker_timeout=300, bootstrap_repeats=2000, detail_limit=200):
    if output.exists():
        raise ValueError("Choose a new benchmark directory; existing results are never overwritten")
    if split not in {"development", "test"} or overlap_policy not in {"error", "exclude"}:
        raise ValueError("Choose development/test and error/exclude overlap policy")
    for value, low, high, name in ((repeats, 1, 20, "repeats"), (warmups, 0, 5, "warmups"),
        (worker_timeout, 1, 3600, "timeout"), (bootstrap_repeats, 1, 10_000, "bootstrap repeats"), (detail_limit, 0, 2000, "detail limit")):
        if type(value) is not int or not low <= value <= high:
            raise ValueError(f"Invalid {name}: choose {low}..{high}")
    if not modes or len(set(modes)) != len(modes) or any(mode not in MODES for mode in modes):
        raise ValueError("Choose unique cold-process and/or warm-session modes")
    if split == "development" and (test_purpose is not None or protocol_path is not None):
        raise ValueError("Holdout release/test purpose applies only to test runs")
    if split == "test" and ((test_purpose == "regression") == (protocol_path is not None)):
        raise ValueError("Test runs need exactly one of --test-purpose regression or --protocol for a reserved release")
    if test_purpose not in {None, "regression"}:
        raise ValueError("Unknown test purpose")
    models, inventory = model_inventory(model_paths)
    if any(m.format == "docify.measurement-pair-matcher" for m in models):
        raise ValueError("Measurement models require shared capped inputs; use benchmark-external")
    names = [m["kind"] for m in inventory]
    if baseline not in {*METHODS, *names}:
        raise ValueError("Choose a baseline included in the comparison")
    manifest, manifest_sha, _ = load_wdc(manifest_path)
    ids = [i for model in models for i in model.definition.train + (model.definition.development if split == "test" else [])]
    ids += [identity(c) for c in manifest.cases if c.split == "train" or split == "test" and c.split == "development"]
    selected = [c for c in manifest.cases if c.split == split]
    excluded = overlaps(selected, ids)
    if excluded and (overlap_policy != "exclude" or split != "test" or protocol_path is not None):
        raise ValueError("Selected pairs overlap training/selection bytes or IDs; only a disclosed regression test may exclude overlaps")
    if len(excluded) == len(selected):
        raise ValueError("No evaluated cases remain")
    encoder_identity = None
    if any(m.format == "docify.semantic-pair-matcher" for m in models):
        if encoder_path is None:
            raise ValueError("Semantic benchmarks require --encoder")
        from .semantic_encoder import verify_encoder
        encoder_identity = verify_encoder(encoder_path)
    host = environment()  # Dependency/environment check happens before outputs or holdout exposure.
    release = verify_release(protocol_path, manifest_path, inventory, baseline) if protocol_path is not None else None
    plan = {"format": "docify.benchmark-plan", "format_version": 1, "docify_version": __version__,
        "created_at": datetime.now(timezone.utc).isoformat(), "manifest": str(manifest_path.resolve()),
        "manifest_sha256": manifest_sha, "archive_sha256": manifest.archive.sha256, "models": inventory,
        "split": split, "purpose": "development" if split == "development" else "reserved-holdout-release" if release else "previously-inspected-regression",
        "baseline": baseline, "repeats": repeats, "warmups": warmups, "modes": list(modes), "timeout_per_pass_seconds": worker_timeout,
        "bootstrap_repeats": bootstrap_repeats, "excluded_pairs": [c.table_name for c in excluded],
        "encoder": str(encoder_path.resolve()) if encoder_identity is not None else None, "encoder_identity": encoder_identity,
        "environment": host, "implementation_sha256": source_hashes(), "release": release,
        "measurement_policy": "Cold: one fresh worker per repetition. Warm: one fresh worker per method with setup, warmups then measured repetitions. Fresh embeddings every pass; no cross-model/persistent cache. OS file cache is uncontrolled."}
    plan_sha = digest(plan)
    output.parent.mkdir(parents=True, exist_ok=True); output.mkdir(mode=0o700)
    write_json(output / "plan.json", {"definition": plan, "sha256": plan_sha})
    write_json(output / "run-state.json", {"status": "running", "plan_sha256": plan_sha})
    workers = output / "workers"; workers.mkdir()
    started = time.perf_counter()
    results, references, first_population, first_identities, first_official = {}, {}, None, None, None
    child_environment = {**os.environ, "ORT_DISABLE_TELEMETRY": "1", "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"}
    try:
        if release is not None:
            consume_release(release, output)
        for method in [*METHODS, *names]:
            spec = next((m for m in inventory if m["kind"] == method), None)
            mode_results, expected_metrics = {}, None
            for mode in modes:
                responses = []
                for index in range(repeats if mode == "cold-process" else 1):
                    label = f"{method}-{mode}-{index + 1:03d}"
                    folder = workers / label; folder.mkdir()
                    request = {"mode": mode, "method": method, "split": split,
                        "model_path": spec["path"] if spec else None, "model_sha256": spec["definition_sha256"] if spec else None,
                        "model_file_sha256": spec["file_sha256"] if spec else None, "manifest": plan["manifest"],
                        "manifest_sha256": manifest_sha, "archive_sha256": manifest.archive.sha256,
                        "excluded_pairs": plan["excluded_pairs"], "encoder": plan["encoder"],
                        "repeats": 1 if mode == "cold-process" else repeats, "warmups": 0 if mode == "cold-process" else warmups,
                        "reference_predictions": str(references[method].resolve()) if method in references else None,
                        "predictions_output": str((folder / "predictions.jsonl").resolve())}
                    request_path, response_path = folder / "request.json", folder / "response.json"
                    write_json(request_path, request)
                    command = [sys.executable, "-m", "docify.benchmark_worker", "--request", str(request_path.resolve()), "--response", str(response_path.resolve())]
                    print(f"Benchmark: {label}; {request['warmups']} warmup(s), {request['repeats']} measured pass(es)", file=sys.stderr, flush=True)
                    before = time.perf_counter()
                    with (folder / "worker.log").open("w", encoding="utf-8") as log:
                        try:
                            completed = subprocess.run(command, env=child_environment, stdout=log, stderr=subprocess.STDOUT,
                                timeout=worker_timeout * (request["repeats"] + request["warmups"]) + 15)
                        except subprocess.TimeoutExpired as error:
                            raise ValueError(f"Worker timed out: {label}; inspect {folder / 'worker.log'}") from error
                    process_seconds = time.perf_counter() - before
                    if completed.returncode != 0:
                        raise ValueError(f"Worker failed: {label}; inspect {folder / 'worker.log'}")
                    response = read_json(response_path)
                    if response.get("format") != "docify.benchmark-worker" or response.get("method") != method or response.get("mode") != mode or response.get("manifest_sha256") != manifest_sha:
                        raise ValueError("Worker returned an unexpected experiment identity")
                    if len(response["passes"]) != request["repeats"]:
                        raise ValueError("Worker returned the wrong repetition count")
                    if expected_metrics is not None and response["metrics"] != expected_metrics:
                        raise ValueError("Frozen metrics changed across workers/modes")
                    expected_metrics = response["metrics"]
                    if first_population is not None and (response["evaluated"] != first_population or response["evaluated_case_identities"] != first_identities or response["official_selected_split"] != first_official):
                        raise ValueError("Compared methods used different evaluated populations")
                    first_population = response["evaluated"]; first_identities = response["evaluated_case_identities"]
                    first_official = response["official_selected_split"]
                    if method not in references:
                        references[method] = folder / "predictions.jsonl"
                    response["coordinator_process_wall_seconds"] = process_seconds
                    responses.append(response)
                passes = [p for response in responses for p in response["passes"]]
                mode_results[mode] = {"prediction_seconds": distribution([p["prediction_seconds"] for p in passes]),
                    "prediction_cpu_seconds": distribution([p["prediction_cpu_seconds"] for p in passes]),
                    "scoring_sampled_peak_rss_bytes": distribution([p["scoring_sampled_peak_rss_bytes"] for p in passes]),
                    "worker_sampled_peak_rss_bytes": distribution([r["memory"]["sampled_worker_peak_rss_bytes"] for r in responses]),
                    "worker_process_wall_seconds": distribution([r["coordinator_process_wall_seconds"] for r in responses]),
                    "setup": [r["setup"] for r in responses], "passes": passes,
                    "memory": [r["memory"] for r in responses], "worker_environment": responses[0]["environment"],
                    "worker_count": len(responses), "warmups_per_worker": request["warmups"]}
            results[method] = {"threshold": spec["threshold"] if spec else .55, **expected_metrics, "modes": mode_results}
        if load_wdc(manifest_path)[1] != manifest_sha or model_inventory(model_paths)[1] != inventory or source_hashes() != plan["implementation_sha256"]:
            raise ValueError("Corpus, models or implementation changed during the suite")
        if encoder_identity is not None:
            from .semantic_encoder import verify_encoder
            if verify_encoder(encoder_path) != encoder_identity:
                raise ValueError("Encoder identity changed during the suite")
        if protocol_path is not None:
            # Revalidate the frozen file itself after release (without requiring an unused ledger).
            from .benchmark_protocol import open_seal
            if open_seal(protocol_path, "docify.benchmark-protocol")[1] != release["protocol_sha256"]:
                raise ValueError("Frozen holdout protocol changed during scoring")
        candidates_path = output / "candidate-results.jsonl"
        size = 0
        with candidates_path.open("xb") as handle:
            for path in references.values():
                with path.open("rb") as source:
                    while chunk := source.read(1024 * 1024):
                        size += len(chunk)
                        if size > MAX_REPORT_BYTES:
                            raise ValueError("Combined candidate diagnostics exceed 64 MiB; use a smaller corpus/model comparison")
                        handle.write(chunk)
        report = {"format": "docify.benchmark-suite", "format_version": 1, "docify_version": __version__,
            "plan_sha256": plan_sha, "split": split, "purpose": plan["purpose"], "baseline": baseline,
            "manifest_sha256": manifest_sha, "archive_sha256": manifest.archive.sha256,
            "models": {m["kind"]: m["definition_sha256"] for m in inventory}, "evaluated": first_population,
            "official_selected_split": first_official,
            "evaluated_case_identities": first_identities, "overlap_policy": overlap_policy,
            "excluded_pairs": [{"table_pair": c.table_name, "source_sha256": c.source.sha256, "target_sha256": c.target.sha256} for c in excluded],
            "methods": results, "repeats": repeats, "warmups": warmups, "modes": list(modes),
            "candidate_predictions_sha256": file_sha(candidates_path), "implementation_sha256": plan["implementation_sha256"],
            "environment": host, "total_seconds": time.perf_counter() - started,
            "notes": [plan["measurement_policy"], "Prediction time excludes model/corpus loading, profiling, encoder construction, metrics and diagnostics. Semantic substages are recorded; lexical preparation remains inside the legacy scorer.",
                "Warm worker wall/RSS cover its setup, warmups and all passes; cold worker wall/RSS cover one pass. Scoring-window samples include loaded corpus/model/native state and can miss short peaks. These are not incremental model RAM or database throughput.",
                "OS file cache is uncontrolled. Cold means a new Python process/session, not flushed filesystem caches. All thread controls and hardware/container metadata are recorded.",
                "Only explicit labels define errors and denominators. Unknown proposals remain separate and all predictions unconfirmed.",
                "No model selection or threshold fitting occurs. Test-regression output cannot be relabeled as a fresh holdout. The reservation is a procedural workflow guard, not access control over local files."]}
        analyses = analyze_data(report, load_predictions(candidates_path), baseline=baseline, bootstrap_repeats=bootstrap_repeats, detail_limit=detail_limit)
        analyses["analysis.json"]["source_sha256"] = {"plan": plan_sha, "predictions": report["candidate_predictions_sha256"]}
        for name, value in analyses.items():
            if name.endswith(".json"): write_json(output / name, value)
            else: (output / name).write_text(value, encoding="utf-8")
        costs = []
        for method, values in results.items():
            for mode, measured in values["modes"].items():
                costs.append({"method": method, "mode": mode, "repeats": repeats,
                    "precision": values["precision"]["value"], "recall": values["recall"]["value"], "f1": values["f1"]["value"],
                    "unknown_proposals": values["unknown_positive_proposals_requiring_review"], "all_proposals": values["all_positive_proposals_requiring_review"],
                    "prediction_median_seconds": measured["prediction_seconds"]["median"], "prediction_min_seconds": measured["prediction_seconds"]["min"],
                    "prediction_max_seconds": measured["prediction_seconds"]["max"], "prediction_stdev_seconds": measured["prediction_seconds"]["stdev"],
                    "scoring_sampled_peak_rss_bytes": measured["scoring_sampled_peak_rss_bytes"]["max"],
                    "worker_sampled_peak_rss_bytes": measured["worker_sampled_peak_rss_bytes"]["max"]})
        (output / "results.csv").write_text(csv_text(costs, list(costs[0])), encoding="utf-8")
        cost_headers = ["Method", "Mode", "Measured passes", "Median scoring (s)", "Scoring peak RSS (MiB)", "Worker peak RSS (MiB)"]
        cost_rows = [[r["method"], r["mode"], repeats, f"{r['prediction_median_seconds']:.6f}",
            f"{r['scoring_sampled_peak_rss_bytes']/2**20:.2f}", f"{r['worker_sampled_peak_rss_bytes']/2**20:.2f}"] for r in costs]
        html_path = output / "report.html"
        doc = html_path.read_text(encoding="utf-8")
        block = "<h2>Repeated resource measurements</h2>" + table_html(cost_headers, cost_rows) + "<ul>" + "".join("<li>" + html.escape(n) + "</li>" for n in report["notes"]) + "</ul>"
        doc = doc.replace("</body>", block + "</body>")
        html_path.write_text(doc, encoding="utf-8")
        md_path = output / "report.md"
        with md_path.open("a", encoding="utf-8") as handle:
            handle.write("\n## Repeated resource measurements\n\n| " + " | ".join(cost_headers) + " |\n| " + " | ".join("---" for _ in cost_headers) + " |\n")
            handle.write("\n".join("| " + " | ".join(map(str, row)) + " |" for row in cost_rows) + "\n\n")
            handle.write("\n".join("- " + note for note in report["notes"]) + "\n")
        write_json(output / "summary.json", report)
        write_json(output / "run-state.json", {"status": "complete", "plan_sha256": plan_sha, "summary_sha256": file_sha(output / "summary.json")})
        return report
    except BaseException as error:
        write_json(output / "run-state.json", {"status": "failed", "plan_sha256": plan_sha,
            "error_type": type(error).__name__, "message": str(error), "holdout_exposure_may_be_recorded": release is not None})
        raise
