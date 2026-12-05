"""Sequential comparisons against pinned external matchers on a shared input."""
from __future__ import annotations

from datetime import datetime, timezone
import os
from pathlib import Path
import subprocess
import sys
import time

from . import __version__
from .benchmark_protocol import model_inventory
from .benchmark_support import distribution, environment, file_sha, read_json, write_json
from .external_matching import CONFIGURATIONS, sampled_entries
from .external_resources import package_identity, verify_resources
from .external_solver import select_cbc, verify_cbc
from .matching_model import digest
from .wdc_data import identity, load_wdc, overlaps


def source_identity():
    return {p.name: file_sha(p) for p in sorted(Path(__file__).parent.glob("*.py"))}


def benchmark_external(manifest_path, *, output, resources, model_paths=(), encoder_path=None,
                       external_methods=tuple(CONFIGURATIONS), split="development", test_purpose=None,
                       overlap_policy="error", sample_rows=20, repeats=5, warmups=1,
                       modes=("cold-process", "warm-session"), worker_timeout=600,
                       baseline="valentine-coma-values", cbc_path=None):
    output = Path(output)
    if output.exists():
        raise ValueError("Choose a new benchmark directory; existing results are never overwritten")
    if split not in {"development", "test"} or overlap_policy not in {"error", "exclude"}:
        raise ValueError("Choose development/test and error/exclude overlap policy")
    if split == "test" and test_purpose != "regression" or split == "development" and test_purpose is not None:
        raise ValueError("Test comparisons require --test-purpose regression; new reserved external holdouts are not supported yet")
    for value, lo, hi, name in ((sample_rows, 1, 1000, "sample rows"), (repeats, 1, 20, "repeats"),
            (warmups, 0, 5, "warmups"), (worker_timeout, 1, 3600, "worker timeout")):
        if type(value) is not int or not lo <= value <= hi:
            raise ValueError(f"Invalid {name}: choose {lo}..{hi}")
    if not external_methods or len(set(external_methods)) != len(external_methods) or any(m not in CONFIGURATIONS for m in external_methods):
        raise ValueError("Choose unique supported external configurations")
    if not modes or len(set(modes)) != len(modes) or any(m not in {"cold-process", "warm-session"} for m in modes):
        raise ValueError("Choose unique cold-process and/or warm-session modes")
    if cbc_path is not None and "valentine-distribution" not in external_methods:
        raise ValueError("--cbc applies only when valentine-distribution is included")
    models, inventory = model_inventory(model_paths) if model_paths else ([], [])
    if any(m.format == "docify.measurement-pair-matcher" and m.definition.sample_rows != sample_rows for m in models):
        raise ValueError("Measurement model sample rows must equal the shared --sample-rows setting")
    manifest_path, resources = Path(manifest_path), Path(resources)
    manifest, manifest_sha, entries = load_wdc(manifest_path)
    identities = [identity(c) for c in manifest.cases if c.split == "train" or split == "test" and c.split == "development"]
    identities += [i for model in models for i in model.definition.train + (model.definition.development if split == "test" else [])]
    selected = [c for c in manifest.cases if c.split == split]
    excluded = overlaps(selected, identities)
    if excluded and (split != "test" or overlap_policy != "exclude"):
        raise ValueError("Selected tables overlap training/selection; disclose regression exclusions explicitly")
    if len(excluded) == len(selected):
        raise ValueError("No evaluated cases remain")
    excluded_names = [c.table_name for c in excluded]
    _, sampled = sampled_entries(manifest, entries, split, excluded_names, sample_rows)
    resource_sha, package = verify_resources(resources), package_identity()
    encoder_details = None
    if any(m.format == "docify.semantic-pair-matcher" for m in models):
        if encoder_path is None:
            raise ValueError("Semantic comparisons require --encoder")
        from .semantic_encoder import verify_encoder
        encoder_details = verify_encoder(Path(encoder_path))
    methods = [{"name": m["kind"], "type": "docify", "model": m, "threshold": m["threshold"]} for m in inventory]
    methods += [{"name": name, "type": "external", "configuration": CONFIGURATIONS[name], "threshold": None} for name in external_methods]
    if baseline not in {m["name"] for m in methods}:
        raise ValueError("Baseline must be one of the included matching configurations")
    cbc_solver = select_cbc(cbc_path) if "valentine-distribution" in external_methods else None
    plan = {"format": "docify.external-plan", "format_version": 1, "docify_version": __version__,
        "created_at": datetime.now(timezone.utc).isoformat(), "manifest": str(manifest_path.resolve()),
        "manifest_sha256": manifest_sha, "archive_sha256": manifest.archive.sha256, "split": split,
        "purpose": "development" if split == "development" else "previously-inspected-regression",
        "official_selected_table_pairs": len(selected), "excluded_pairs": excluded_names,
        "resources": str(resources.resolve()), "resources_sha256": resource_sha, "package": package,
        "cbc_solver": cbc_solver,
        "methods": methods, "baseline": baseline, "sample_rows": sample_rows, "sampled_inputs": sampled,
        "encoder": str(Path(encoder_path).resolve()) if encoder_details is not None else None,
        "encoder_identity": encoder_details, "repeats": repeats, "warmups": warmups, "modes": list(modes),
        "worker_timeout": worker_timeout, "source_sha256": source_identity(), "environment": environment(),
        "input_policy": "First N rows per table, raw headers, all cells clipped to 160 characters. Shared before profiling. Native per-method text normalization and internal caps remain. No external random row subsampling.",
        "decision_policy": "Frozen Docify thresholds; native external proposal selection. Missing external proposals have null scores and predicted=false. No added global one-to-one assignment.",
        "label_policy": "Explicit labels only; unlisted candidate pairs remain unknown. No row-conversion truth or write approval."}
    plan_sha = digest(plan)
    output.mkdir(parents=True, mode=0o700)
    write_json(output / "plan.json", {"definition": plan, "sha256": plan_sha})
    write_json(output / "run-state.json", {"status": "running", "plan_sha256": plan_sha})
    workers = output / "workers"
    workers.mkdir()
    child_env = {**os.environ, "ORT_DISABLE_TELEMETRY": "1", "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"}
    references, results, population = {}, {}, None
    try:
        for spec in methods:
            method, mode_results, expected_metrics = spec["name"], {}, None
            for mode in modes:
                responses = []
                for index in range(repeats if mode == "cold-process" else 1):
                    label = f"{method}-{mode}-{index + 1:03d}"
                    folder = workers / label
                    folder.mkdir()
                    request = {"plan": plan, "plan_sha256": plan_sha, "method": method,
                        "repeats": 1 if mode == "cold-process" else repeats,
                        "warmups": 0 if mode == "cold-process" else warmups,
                        "reference": str(references[method].resolve()) if method in references else None,
                        "predictions_output": str((folder / "predictions.json").resolve())}
                    write_json(folder / "request.json", request)
                    command = [sys.executable, "-m", "docify.external_worker", "--request", str((folder / "request.json").resolve()),
                        "--response", str((folder / "response.json").resolve())]
                    print(f"External benchmark: {label}; shared first {sample_rows} rows per table", file=sys.stderr, flush=True)
                    before = time.perf_counter()
                    with (folder / "worker.log").open("w", encoding="utf-8") as log:
                        try:
                            completed = subprocess.run(command, env=child_env, stdout=log, stderr=subprocess.STDOUT,
                                timeout=worker_timeout * (request["repeats"] + request["warmups"]) + 30)
                        except subprocess.TimeoutExpired as error:
                            raise ValueError(f"Worker timed out: {label}; inspect {folder / 'worker.log'}") from error
                    wall = time.perf_counter() - before
                    if completed.returncode:
                        raise ValueError(f"Worker failed: {label}; inspect {folder / 'worker.log'}")
                    response = read_json(folder / "response.json")
                    if (response.get("format") != "docify.external-worker" or response.get("method") != method or
                            response.get("plan_sha256") != plan_sha or len(response["passes"]) != request["repeats"]):
                        raise ValueError("Worker returned an unexpected frozen identity or repetition count")
                    if population is not None and response["evaluated"] != population:
                        raise ValueError("Compared methods used different populations")
                    population = response["evaluated"]
                    if expected_metrics is not None and response["metrics"] != expected_metrics:
                        raise ValueError("Metrics changed between modes or workers")
                    expected_metrics = response["metrics"]
                    if method not in references:
                        references[method] = folder / "predictions.json"
                    response["process_wall_seconds"] = wall
                    responses.append(response)
                passes = [p for r in responses for p in r["passes"]]
                mode_results[mode] = {"matching_seconds": distribution([p["matching_seconds"] for p in passes]),
                    "matching_cpu_seconds": distribution([p["matching_cpu_seconds"] for p in passes]),
                    "scoring_sampled_peak_rss_bytes": distribution([p["scoring_sampled_peak_rss_bytes"] for p in passes]),
                    "worker_peak_rss_bytes": distribution([r["memory"]["sampled_worker_peak_rss_bytes"] for r in responses]),
                    "process_wall_seconds": distribution([r["process_wall_seconds"] for r in responses]),
                    "worker_count": len(responses), "passes": passes, "setup": [r["setup"] for r in responses]}
            results[method] = {"type": spec["type"], "threshold": spec["threshold"], **expected_metrics, "modes": mode_results}
        if (load_wdc(manifest_path)[1] != manifest_sha or source_identity() != plan["source_sha256"] or
                package_identity() != package or verify_resources(resources) != resource_sha or
                (model_paths and model_inventory(model_paths)[1] != inventory)):
            raise ValueError("Frozen inputs, implementation or dependencies changed during the comparison")
        if encoder_details is not None:
            from .semantic_encoder import verify_encoder
            if verify_encoder(Path(encoder_path)) != encoder_details:
                raise ValueError("Frozen encoder changed during the comparison")
        if cbc_solver is not None:
            verify_cbc(cbc_solver)
        report = {"format": "docify.external-benchmark", "format_version": 1, "plan_sha256": plan_sha,
            "split": split, "purpose": plan["purpose"], "evaluated": population, "sample_rows": sample_rows,
            "excluded_pairs": excluded_names, "methods": results, "package": package, "baseline": baseline,
            "cbc_solver": cbc_solver,
            "notes": [plan["input_policy"], plan["decision_policy"], plan["label_policy"],
                "This shared-window protocol differs from historical full-table Docify runs; rerun every compared method together.",
                "Matching wall time includes method-specific input construction, feature generation, fresh semantic encoding and native external selection. Common profiling, library imports, model/encoder loading and metric calculations are outside that timer.",
                "Cold uses fresh workers. Warm reuses one worker with native caches and fresh semantic encoding each pass. OS caches are uncontrolled.",
                "RSS is sampled whole-worker resident memory, not incremental model RAM. One warm-worker peak is one process observation.",
                "When included, DistributionBased uses a preflight-tested CBC executable through PuLP.COIN_CMD, retaining Valentine's optimization model and solver arguments. Its path, version and binary hash are frozen; solver builds can differ across hosts. Matching wall time includes CBC execution; worker CPU time and RSS exclude the CBC child process.",
                "Ranking is recall in each method's returned list, with no invented positions for unreturned pairs. Complete proposal-set accuracy is available only for fully labeled tables.",
                "External configurations retain native defaults at one process; no global one-to-one filtering, test tuning, database operations or new independent holdout claim."]}
        from .external_reports import publish_reports
        publish_reports(output, report, references)
        write_json(output / "summary.json", report)
        write_json(output / "run-state.json", {"status": "complete", "plan_sha256": plan_sha,
            "summary_sha256": file_sha(output / "summary.json")})
        return report
    except BaseException as error:
        write_json(output / "run-state.json", {"status": "failed", "plan_sha256": plan_sha,
            "error_type": type(error).__name__, "message": str(error)})
        raise
