from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from .engine import build_preview, dumps, extended, mongo_document
from .inference import infer_schema, profile_dataset, suggest_mappings
from .models import ReviewPlan, TargetSchema
from .parsers import parse_file


def main():
    parser = argparse.ArgumentParser(prog="docify")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve", help="Start the local review interface")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--env-file", type=Path, help="Explicit settings file; its values override exported variables")
    analyze = commands.add_parser("analyze", help="Create profiles and a review plan; never writes to MongoDB")
    analyze.add_argument("files", nargs="+")
    analyze.add_argument("--schema", type=Path)
    analyze.add_argument("--output", type=Path, required=True)
    preview = commands.add_parser("preview", help="Validate an edited, approved review plan")
    preview.add_argument("files", nargs="+")
    preview.add_argument("--plan", type=Path, required=True)
    preview.add_argument("--output", type=Path, required=True)
    import_prepare = commands.add_parser("prepare-import-comparison", help="Generate pinned synthetic import tasks and separate domain-family evaluation cases")
    import_prepare.add_argument("--size", type=int, action="append", help="Repeat for input row counts, 10..10000; default 100 and 1000")
    import_prepare.add_argument("--seed", type=int, default=42)
    import_prepare.add_argument("--output", type=Path, required=True)
    final_prepare = commands.add_parser("prepare-final-benchmark", help="Prepare four relatedness scenarios and nested JSON import fixtures without evaluation")
    final_prepare.add_argument("--size", type=int, action="append")
    final_prepare.add_argument("--rows", type=int, default=100, help="Rows per matching table, independently of import sizes")
    final_prepare.add_argument("--seed", type=int, default=42)
    final_prepare.add_argument("--output", type=Path, required=True)
    relatedness = commands.add_parser("benchmark-relatedness", help="Compare COMA and frozen models across four flat/nested relatedness scenarios")
    relatedness.add_argument("--manifest", type=Path, required=True)
    relatedness.add_argument("--resources", type=Path, required=True)
    relatedness.add_argument("--model", type=Path, action="append", required=True)
    relatedness.add_argument("--sample-rows", type=int, default=20)
    relatedness.add_argument("--split", choices=("development", "holdout"), default="development")
    relatedness.add_argument("--trials", type=int, default=3)
    relatedness.add_argument("--worker-timeout", type=int, default=1800)
    relatedness.add_argument("--protocol", type=Path)
    relatedness.add_argument("--output", type=Path, required=True)
    relatedness_freeze = commands.add_parser("freeze-relatedness", help="Freeze the four-scenario protocol before a one-use source-family holdout")
    relatedness_freeze.add_argument("--manifest", type=Path, required=True)
    relatedness_freeze.add_argument("--development-run", type=Path, required=True)
    relatedness_freeze.add_argument("--trials", type=int, default=3)
    relatedness_freeze.add_argument("--output", type=Path, required=True)
    import_compare = commands.add_parser("compare-import-runs", help="Compare completed row-wise/batched runs with identical code, models, cases and outcomes")
    import_compare.add_argument("--baseline-run", type=Path, required=True)
    import_compare.add_argument("--candidate-run", type=Path, required=True)
    import_compare.add_argument("--output", type=Path, required=True)
    import_bench = commands.add_parser("benchmark-imports", help="Compare matchers inside the same reviewed import pipeline")
    import_bench.add_argument("--manifest", type=Path, required=True)
    import_bench.add_argument("--resources", type=Path)
    import_bench.add_argument("--model", type=Path, action="append", default=[])
    import_bench.add_argument("--method", choices=("docify-hybrid", "docify-profile", "valentine-coma-values", "valentine-coma-values-profile"), action="append")
    import_bench.add_argument("--size", type=int, action="append", default=[])
    import_bench.add_argument("--split", choices=("development", "holdout"), default="development")
    import_bench.add_argument("--sample-rows", type=int, default=20)
    import_bench.add_argument("--backend", choices=("offline", "mongodb"), default="offline")
    import_bench.add_argument("--batch-size", type=int, default=500)
    import_bench.add_argument("--unique-check-mode", choices=("row-wise", "batched"), default="row-wise")
    import_bench.add_argument("--trials", type=int, default=3)
    import_bench.add_argument("--worker-timeout", type=int, default=1800)
    import_bench.add_argument("--order-seed", type=int, default=42)
    import_bench.add_argument("--confirm-benchmark-writes", action="store_true")
    import_bench.add_argument("--protocol", type=Path)
    import_bench.add_argument("--output", type=Path, required=True)
    import_freeze = commands.add_parser("freeze-import-comparison", help="Freeze inputs, configurations and implementation before synthetic holdout evaluation")
    import_freeze.add_argument("--manifest", type=Path, required=True)
    import_freeze.add_argument("--development-run", type=Path, required=True)
    import_freeze.add_argument("--trials", type=int, default=3)
    import_freeze.add_argument("--backend", choices=("offline", "mongodb"))
    import_freeze.add_argument("--output", type=Path, required=True)
    import_propose = commands.add_parser("propose-import", help="Create an unapproved application review plan using a supplied reference table")
    import_propose.add_argument("source", type=Path)
    import_propose.add_argument("--schema", type=Path, required=True)
    import_propose.add_argument("--reference", type=Path, required=True)
    import_propose.add_argument("--method", choices=("docify-hybrid", "docify-profile", "valentine-coma-values", "valentine-coma-values-profile"), default="docify-profile")
    import_propose.add_argument("--resources", type=Path)
    import_propose.add_argument("--sample-rows", type=int, default=20)
    import_propose.add_argument("--output", type=Path, required=True)
    evaluate = commands.add_parser("evaluate", help="Run a pinned labeled corpus offline; never writes to MongoDB")
    evaluate.add_argument("--manifest", type=Path, required=True)
    evaluate.add_argument("--split", choices=("smoke", "train", "development", "test"), required=True)
    evaluate.add_argument("--output", type=Path, required=True, help="New results directory; never overwrites an earlier run")
    evaluate.add_argument("--case-timeout", type=int, choices=range(1, 601), default=120, metavar="1..600")
    train = commands.add_parser("train", help="Fit an offline matcher using train/development splits; no database writes")
    train.add_argument("--manifest", type=Path, required=True)
    train.add_argument("--model", choices=("logistic", "gradient-boosting"), required=True)
    train.add_argument("--output", type=Path, required=True, help="New directory for JSON model and diagnostics")
    train.add_argument("--seed", type=int, default=42)
    train.add_argument("--minimum-precision", type=float, default=0.95)
    frozen = commands.add_parser("evaluate-model", help="Compare a frozen JSON matcher with four rules offline")
    frozen.add_argument("--manifest", type=Path, required=True)
    frozen.add_argument("--model", type=Path, required=True, help="Path to model.json")
    frozen.add_argument("--split", choices=("development", "test"), required=True)
    frozen.add_argument("--output", type=Path, required=True)
    wdc_prepare = commands.add_parser("prepare-wdc", help="Audit and pin a local T2D-SM-WH ZIP; no extraction or database writes")
    wdc_prepare.add_argument("--archive", type=Path, required=True)
    wdc_prepare.add_argument("--output", type=Path, required=True)
    wdc_train = commands.add_parser("train-wdc", help="Fit explicit WDC pair labels; never invent row-conversion truth")
    wdc_train.add_argument("--manifest", type=Path, required=True)
    wdc_train.add_argument("--model", choices=("logistic", "gradient-boosting"), required=True)
    wdc_train.add_argument("--output", type=Path, required=True)
    wdc_train.add_argument("--seed", type=int, default=42)
    text_train = commands.add_parser("train-text-wdc", help="Fit train-only TF-IDF text and combined pair matchers offline")
    text_train.add_argument("--manifest", type=Path, required=True)
    text_train.add_argument("--model", choices=("tfidf", "tfidf-rules", "tfidf-headers"), required=True)
    text_train.add_argument("--output", type=Path, required=True)
    text_train.add_argument("--seed", type=int, default=42)
    measure_train = commands.add_parser("train-measurements-wdc", help="Fit four fixed lexical/unit/quantity ablations using train labels and frozen vocabulary")
    measure_train.add_argument("--manifest", type=Path, required=True)
    measure_train.add_argument("--base-model", type=Path, required=True)
    measure_train.add_argument("--sample-rows", type=int, default=20)
    measure_train.add_argument("--seed", type=int, default=42)
    measure_train.add_argument("--output", type=Path, required=True)
    encoder_prepare = commands.add_parser("prepare-encoder", help="Download and verify the pinned public MiniLM CPU encoder")
    encoder_prepare.add_argument("--output", type=Path, required=True)
    semantic_train = commands.add_parser("train-semantic-wdc", help="Fit a logistic head on frozen local MiniLM features")
    semantic_train.add_argument("--manifest", type=Path, required=True)
    semantic_train.add_argument("--encoder", type=Path, required=True)
    semantic_train.add_argument("--model", choices=("semantic", "semantic-rules"), required=True)
    semantic_train.add_argument("--output", type=Path, required=True)
    semantic_train.add_argument("--seed", type=int, default=42)
    wdc_evaluate = commands.add_parser("evaluate-wdc", help="Compare frozen pair models and four rule controls")
    wdc_evaluate.add_argument("--manifest", type=Path, required=True)
    wdc_evaluate.add_argument("--model", type=Path, action="append", required=True, help="Repeat for up to seven frozen classical/text/semantic models")
    wdc_evaluate.add_argument("--encoder", type=Path, help="Pinned local encoder directory; required for semantic models")
    wdc_evaluate.add_argument("--split", choices=("development", "test"), required=True)
    wdc_evaluate.add_argument("--overlap-policy", choices=("error", "exclude"), default="error")
    wdc_evaluate.add_argument("--output", type=Path, required=True)
    wdc_evaluate.add_argument("--measure-memory", action="store_true", help="Replay scoring to measure Python allocations separately from timing")
    suite = commands.add_parser("benchmark-suite", help="Repeat frozen matchers in isolated workers and export audited errors/reports")
    suite.add_argument("--manifest", type=Path, required=True)
    suite.add_argument("--model", type=Path, action="append", required=True)
    suite.add_argument("--encoder", type=Path)
    suite.add_argument("--split", choices=("development", "test"), default="development")
    suite.add_argument("--baseline", default="tfidf")
    suite.add_argument("--mode", choices=("cold-process", "warm-session"), action="append")
    suite.add_argument("--repeats", type=int, default=5)
    suite.add_argument("--warmups", type=int, default=1)
    suite.add_argument("--worker-timeout", type=int, default=300, help="Seconds allowed per scoring/warmup pass, plus startup allowance")
    suite.add_argument("--bootstrap-repeats", type=int, default=2000)
    suite.add_argument("--detail-limit", type=int, default=200)
    suite.add_argument("--overlap-policy", choices=("error", "exclude"), default="error")
    suite.add_argument("--test-purpose", choices=("regression",))
    suite.add_argument("--protocol", type=Path, help="Frozen protocol for a one-release reserved holdout")
    suite.add_argument("--output", type=Path, required=True)
    external_prepare = commands.add_parser("prepare-external", help="Explicitly download and verify pinned external matching resources")
    external_prepare.add_argument("--output", type=Path, required=True)
    external = commands.add_parser("benchmark-external", help="Compare pinned Valentine configurations with frozen Docify matchers on shared inputs")
    external.add_argument("--manifest", type=Path, required=True)
    external.add_argument("--resources", type=Path, required=True)
    external.add_argument("--model", type=Path, action="append", default=[])
    external.add_argument("--encoder", type=Path)
    external.add_argument("--cbc", type=Path, help="Explicit CBC executable for DistributionBased; tested and fingerprinted before workers start")
    external.add_argument("--external", choices=("valentine-coma-schema", "valentine-coma-values", "valentine-cupid", "valentine-distribution"), action="append")
    external.add_argument("--baseline", default="valentine-coma-values")
    external.add_argument("--split", choices=("development", "test"), default="development")
    external.add_argument("--test-purpose", choices=("regression",))
    external.add_argument("--overlap-policy", choices=("error", "exclude"), default="error")
    external.add_argument("--sample-rows", type=int, default=20)
    external.add_argument("--mode", choices=("cold-process", "warm-session"), action="append")
    external.add_argument("--repeats", type=int, default=5)
    external.add_argument("--warmups", type=int, default=1)
    external.add_argument("--worker-timeout", type=int, default=600)
    external.add_argument("--output", type=Path, required=True)
    external_analysis = commands.add_parser("analyze-external", help="Audit saved development-only external matching errors without rescoring")
    external_analysis.add_argument("--run", type=Path, required=True)
    external_analysis.add_argument("--baseline", default="valentine-coma-values")
    external_analysis.add_argument("--method", default="tfidf")
    external_analysis.add_argument("--bootstrap-repeats", type=int, default=2000)
    external_analysis.add_argument("--detail-limit", type=int, default=100)
    external_analysis.add_argument("--output", type=Path, required=True)
    analysis = commands.add_parser("analyze-benchmark", help="Analyze existing WDC/suite predictions without rerunning or fitting models")
    analysis.add_argument("--run", type=Path, required=True)
    analysis.add_argument("--baseline", default="tfidf")
    analysis.add_argument("--bootstrap-repeats", type=int, default=2000)
    analysis.add_argument("--detail-limit", type=int, default=200)
    analysis.add_argument("--output", type=Path, required=True)
    reservation = commands.add_parser("reserve-benchmark", help="Pin a reviewed CSV-pair corpus and declared lineage groups without parsing annotations")
    reservation.add_argument("--manifest", type=Path, required=True)
    reservation.add_argument("--groups", type=Path, required=True)
    reservation.add_argument("--reference-manifest", type=Path, action="append", default=[])
    reservation.add_argument("--output", type=Path, required=True)
    frozen_suite = commands.add_parser("freeze-benchmark", help="Freeze models, thresholds and baseline before a reserved test release")
    frozen_suite.add_argument("--reservation", type=Path, required=True)
    frozen_suite.add_argument("--model", type=Path, action="append", required=True)
    frozen_suite.add_argument("--baseline", default="tfidf")
    frozen_suite.add_argument("--output", type=Path, required=True)
    school = commands.add_parser("prepare-workload", help="Generate pinned synthetic students, courses and enrollments; no database writes")
    school.add_argument("--rows", type=int, default=1000, help="Number of logical enrollments, 100..1000000")
    school.add_argument("--seed", type=int, default=42)
    school.add_argument("--variant", choices=("clean", "aliases"), default="clean")
    school.add_argument("--distribution", choices=("uniform", "skewed"), default="uniform")
    school.add_argument("--output", type=Path, required=True)
    physical = commands.add_parser("plan-database", help="Freeze five-model mapping and shared physical-design plans offline")
    physical.add_argument("--manifest", type=Path, required=True)
    physical.add_argument("--model", type=Path, action="append", default=[])
    physical.add_argument("--encoder", type=Path)
    physical.add_argument("--workload", choices=("student-read", "course-read", "write-heavy"), default="student-read")
    physical.add_argument("--mapping-policy", choices=("strict", "oracle-assisted"), default="strict")
    physical.add_argument("--minimum-margin", type=float, default=0.)
    physical.add_argument("--max-children", type=int, default=10000)
    physical.add_argument("--output", type=Path, required=True)
    compass_prepare = commands.add_parser("prepare-compass-import", help="Lease empty disposable collections for an optional manual Compass CSV parity check")
    compass_prepare.add_argument("--manifest", type=Path, required=True)
    compass_prepare.add_argument("--output", type=Path, required=True)
    compass_prepare.add_argument("--confirm-benchmark-writes", action="store_true")
    compass_check = commands.add_parser("check-compass-import", help="Read-only verification of manually imported CSVs against their pinned facts and structure")
    compass_check.add_argument("--session", type=Path, required=True)
    compass_check.add_argument("--output", type=Path, required=True)
    compass_check.add_argument("--compass-version")
    compass_check.add_argument("--type-notes")
    compass_cleanup = commands.add_parser("cleanup-compass-import", help="Remove only the leased generated manual-import collections after ownership checks")
    compass_cleanup.add_argument("--session", type=Path, required=True)
    compass_cleanup.add_argument("--confirm-benchmark-writes", action="store_true")
    database = commands.add_parser("benchmark-database", help="Run isolated MongoDB loading/query trials from a reviewed plan")
    database.add_argument("--plan", type=Path, required=True)
    matrix = commands.add_parser("database-suite", help="Generate, plan and benchmark several sizes/workloads in one command")
    matrix.add_argument("--rows", type=int, nargs="+", default=[1000])
    matrix.add_argument("--workload", choices=("student-read", "course-read", "write-heavy"), nargs="+", default=["student-read"])
    matrix.add_argument("--model", type=Path, action="append", default=[])
    matrix.add_argument("--encoder", type=Path)
    matrix.add_argument("--seed", type=int, default=42)
    matrix.add_argument("--variant", choices=("clean", "aliases"), default="clean")
    matrix.add_argument("--distribution", choices=("uniform", "skewed"), default="uniform")
    matrix.add_argument("--mapping-policy", choices=("strict", "oracle-assisted"), default="strict")
    matrix.add_argument("--minimum-margin", type=float, default=0.)
    matrix.add_argument("--max-children", type=int, default=10000)
    for command in (database, matrix):
        command.add_argument("--output", type=Path, required=True)
        command.add_argument("--confirm-benchmark-writes", action="store_true")
        command.add_argument("--trials", type=int, default=5)
        command.add_argument("--iterations", type=int, default=100)
        command.add_argument("--warmups", type=int, default=10)
        command.add_argument("--timeout-ms", type=int, default=30000)
        command.add_argument("--worker-timeout", type=int, default=1800)
        command.add_argument("--batch-size", type=int, default=500)
        command.add_argument("--keep-databases", action="store_true")
    args = parser.parse_args()
    if args.command == "serve":
        if args.env_file is not None:
            if not args.env_file.is_file():
                parser.error(f"Settings file was not found: {args.env_file}")
            from dotenv import load_dotenv
            load_dotenv(args.env_file, override=True, interpolate=False, encoding="utf-8-sig")
        import uvicorn
        uvicorn.run("docify.api:app", host="127.0.0.1", port=args.port)
        return
    try:
        if args.command == "prepare-final-benchmark":
            from .nested_import_corpus import prepare_final_benchmark
            result = prepare_final_benchmark(args.output, sizes=tuple(args.size or (100, 1000)), rows=args.rows, seed=args.seed)
            print(dumps({"output": str(args.output), **result}, indent=2)); return
        if args.command == "benchmark-relatedness":
            from .relatedness_benchmark import benchmark_relatedness
            result = benchmark_relatedness(args.manifest, output=args.output, resources=args.resources, model_paths=args.model,
                sample_rows=args.sample_rows, split=args.split, trials=args.trials, worker_timeout=args.worker_timeout, protocol_path=args.protocol)
            print(dumps({"output": str(args.output), "split": result["split"], "cases": result["case_count"],
                "methods": {k: {"f1": v["quality"]["f1"]["value"], "recall_at_ground_truth": v["quality"]["recall_at_ground_truth"]["value"]} for k, v in result["methods"].items()}}, indent=2)); return
        if args.command == "freeze-relatedness":
            from .relatedness_benchmark import freeze_relatedness
            result = freeze_relatedness(args.manifest, development_run=args.development_run, output=args.output, trials=args.trials)
            print(dumps({"output": str(args.output), "protocol_sha256": result["sha256"], "annotations_parsed": False}, indent=2)); return
        if args.command == "compare-import-runs":
            from .import_comparison import compare_import_runs
            result = compare_import_runs(args.baseline_run, args.candidate_run, output=args.output)
            print(dumps({"output": str(args.output), "methods": result["methods"]}, indent=2)); return
        if args.command == "prepare-import-comparison":
            from .import_corpus import prepare_import_corpus
            report = prepare_import_corpus(args.output, sizes=tuple(args.size or (100, 1000)), seed=args.seed)
            print(dumps({"output": str(args.output), "cases": len(report["cases"]), "data_kind": "synthetic", "evaluated": False}, indent=2))
            return
        if args.command == "benchmark-imports":
            from .import_runner import BUILTINS, benchmark_imports
            report = benchmark_imports(args.manifest, output=args.output, resources=args.resources, model_paths=args.model,
                methods=tuple(args.method or BUILTINS), sizes=tuple(args.size), split=args.split, sample_rows=args.sample_rows,
                backend=args.backend, batch_size=args.batch_size, trials=args.trials, worker_timeout=args.worker_timeout,
                order_seed=args.order_seed, confirm_writes=args.confirm_benchmark_writes, protocol_path=args.protocol,
                unique_check_mode=args.unique_check_mode)
            print(dumps({"output": str(args.output), "split": report["split"], "backend": report["backend"], "cases": report["case_count"],
                "methods": {name: {"mapping_corrections": value["mapping"]["corrections"], "fields": value["mapping"]["fields"],
                    "database_verified_cases": value["database_verified_cases"]} for name, value in report["methods"].items()}}, indent=2))
            return
        if args.command == "freeze-import-comparison":
            from .import_runner import freeze_import_comparison
            report = freeze_import_comparison(args.manifest, development_run=args.development_run, output=args.output,
                trials=args.trials, backend=args.backend)
            print(dumps({"output": str(args.output), "protocol_sha256": report["sha256"], "annotations_parsed": False}, indent=2))
            return
        if args.command == "propose-import":
            from .import_matching import propose_import
            propose_import(args.source, schema_path=args.schema, reference_path=args.reference, method=args.method,
                resources=args.resources, sample_rows=args.sample_rows, output=args.output)
            print(f"Created an unapproved review-plan.json in {args.output}; review mappings and schema before previewing")
            return
        if args.command == "train-measurements-wdc":
            from .measurement_training import train_measurements
            report = train_measurements(args.manifest, base_model_path=args.base_model, output=args.output,
                sample_rows=args.sample_rows, seed=args.seed)
            print(dumps({"output": str(args.output), "train": report["train"], "development": report["development"],
                "models": {k: {"threshold": m["threshold"], "development_metrics": m["development_metrics"]} for k, m in report["models"].items()}}, indent=2))
            return
        if args.command == "analyze-external":
            from .external_analysis import analyze_external
            report = analyze_external(args.run, output=args.output, baseline=args.baseline, method=args.method,
                bootstrap_repeats=args.bootstrap_repeats, detail_limit=args.detail_limit)
            print(dumps({"output": str(args.output), "split": report["split"], "baseline": report["baseline"],
                "method": report["method"], "evaluated": report["evaluated"], "outcomes": report["outcomes"]}, indent=2))
            return
        if args.command == "prepare-external":
            from .external_resources import prepare_external_resources
            print(dumps(prepare_external_resources(args.output), indent=2))
            return
        if args.command == "benchmark-external":
            from .external_benchmark import benchmark_external
            from .external_matching import CONFIGURATIONS
            report = benchmark_external(args.manifest, output=args.output, resources=args.resources,
                model_paths=args.model, encoder_path=args.encoder, external_methods=args.external or tuple(CONFIGURATIONS),
                baseline=args.baseline, split=args.split, test_purpose=args.test_purpose, overlap_policy=args.overlap_policy,
                sample_rows=args.sample_rows, modes=args.mode or ("cold-process", "warm-session"),
                repeats=args.repeats, warmups=args.warmups, worker_timeout=args.worker_timeout, cbc_path=args.cbc)
            print(dumps({"output": str(args.output), "purpose": report["purpose"], "evaluated": report["evaluated"],
                "methods": len(report["methods"]), "plan_sha256": report["plan_sha256"]}, indent=2))
            return
        if args.command in {"prepare-compass-import", "check-compass-import", "cleanup-compass-import"}:
            from .workload_compass import prepare_compass_import, check_compass_import, cleanup_compass_import
            if args.command == "prepare-compass-import":
                report=prepare_compass_import(args.manifest,output=args.output,confirm_writes=args.confirm_benchmark_writes)
            elif args.command == "check-compass-import":
                report=check_compass_import(args.session,output=args.output,compass_version=args.compass_version,type_notes=args.type_notes)
            else:
                report=cleanup_compass_import(args.session,confirm_writes=args.confirm_benchmark_writes)
            print(dumps(report,indent=2))
            return
        if args.command == "prepare-workload":
            from .workload_data import prepare_school
            report = prepare_school(output=args.output, rows=args.rows, seed=args.seed, variant=args.variant, distribution=args.distribution)
            print(dumps({"output": str(args.output), "config": report["config"], "family": report["family"]}, indent=2))
            return
        if args.command == "plan-database":
            from .workload_plan import prepare_database_plan
            report = prepare_database_plan(args.manifest, model_paths=args.model, encoder_path=args.encoder, output=args.output,
                workload=args.workload, mapping_policy=args.mapping_policy, margin=args.minimum_margin, max_children=args.max_children)
            print(dumps({"output": str(args.output), "models": len(report["models"]), "cases": [{"name": c["name"], "status": c["status"], "layout": (c["design"] or {}).get("layout")} for c in report["cases"]]}, indent=2))
            return
        if args.command in {"benchmark-database", "database-suite"}:
            options = dict(output=args.output, confirm_writes=args.confirm_benchmark_writes, trials=args.trials, iterations=args.iterations,
                warmups=args.warmups, timeout_ms=args.timeout_ms, worker_timeout=args.worker_timeout, batch_size=args.batch_size, keep_databases=args.keep_databases)
            if args.command == "database-suite":
                from .workload_suite import database_suite
                report = database_suite(model_paths=args.model, encoder_path=args.encoder, rows=args.rows, workloads=args.workload,
                    seed=args.seed, variant=args.variant, distribution=args.distribution, mapping_policy=args.mapping_policy,
                    margin=args.minimum_margin, max_children=args.max_children, **options)
                result = {"output": str(args.output), "runs": report["runs"]}
            else:
                from .workload_runner import benchmark_database
                report = benchmark_database(args.plan, **options)
                result = {"output": str(args.output), "workload": report["workload"], "cases": {name: c["status"] for name,c in report["cases"].items()}}
            print(dumps(result, indent=2))
            return
        if args.command == "benchmark-suite":
            from .benchmark_runner import benchmark_suite
            report = benchmark_suite(args.manifest, model_paths=args.model, encoder_path=args.encoder, split=args.split,
                baseline=args.baseline, repeats=args.repeats, warmups=args.warmups, modes=args.mode or ("cold-process", "warm-session"),
                worker_timeout=args.worker_timeout, bootstrap_repeats=args.bootstrap_repeats, detail_limit=args.detail_limit,
                overlap_policy=args.overlap_policy, test_purpose=args.test_purpose, protocol_path=args.protocol, output=args.output)
            print(dumps({"output": str(args.output), "split": report["split"], "purpose": report["purpose"],
                "evaluated": report["evaluated"], "methods": len(report["methods"]), "repeats": report["repeats"],
                "modes": report["modes"], "plan_sha256": report["plan_sha256"]}, indent=2))
            return
        if args.command == "analyze-benchmark":
            from .benchmark_analysis import analyze_benchmark
            report = analyze_benchmark(args.run, baseline=args.baseline, bootstrap_repeats=args.bootstrap_repeats,
                detail_limit=args.detail_limit, output=args.output)
            print(dumps({"output": str(args.output), "split": report["split"], "baseline": report["baseline"],
                "labeled_error_counts": report["labeled_error_counts"], "diagnostic_coverage": report["diagnostic_coverage"]}, indent=2))
            return
        if args.command == "reserve-benchmark":
            from .benchmark_protocol import reserve_benchmark
            report = reserve_benchmark(args.manifest, groups_path=args.groups, reference_manifests=args.reference_manifest, output=args.output)
            print(dumps({"output": str(args.output), "corpus": report["declarations"]["corpus_name"],
                "split_table_pairs": report["split_table_pairs"], "annotations_parsed": False}, indent=2))
            return
        if args.command == "freeze-benchmark":
            from .benchmark_protocol import freeze_benchmark
            report = freeze_benchmark(args.reservation, model_paths=args.model, baseline=args.baseline, output=args.output)
            print(dumps({"output": str(args.output), "baseline": report["baseline"], "models": len(report["models"]),
                "test_annotations_parsed": False}, indent=2))
            return
        if args.command == "prepare-encoder":
            from .semantic_encoder import prepare_encoder
            print(dumps({"output": str(args.output), **prepare_encoder(args.output)}, indent=2))
            return
        if args.command == "train-semantic-wdc":
            from .semantic_training import train_semantic_wdc
            report = train_semantic_wdc(args.manifest, kind=args.model, encoder_path=args.encoder, output=args.output, seed=args.seed)
            print(dumps({"output": str(args.output), "model": report["model"], "train": report["train"],
                "development": report["development"], "threshold": report["threshold"],
                "encoder_revision": report["encoder"]["identity"]["revision"],
                "development_f1": report["development_metrics"]["f1"]}, indent=2))
            return
        if args.command == "train-text-wdc":
            from .text_training import train_text_wdc
            report = train_text_wdc(args.manifest, kind=args.model, output=args.output, seed=args.seed)
            print(dumps({"output": str(args.output), "model": report["model"], "train": report["train"],
                "development": report["development"], "threshold": report["threshold"], "vocabulary_terms": report["vocabulary_terms"],
                "vocabulary_sha256": {name: info["selected_terms_sha256"] for name, info in report["vocabulary_selection"].items()},
                "development_f1": report["development_metrics"]["f1"]}, indent=2))
            return
        if args.command == "prepare-wdc":
            from .wdc_data import prepare_wdc
            report = prepare_wdc(args.archive, output=args.output)
            print(dumps({"output": str(args.output), **report}, indent=2))
            return
        if args.command == "train-wdc":
            from .wdc_experiments import train_wdc
            report = train_wdc(args.manifest, kind=args.model, output=args.output, seed=args.seed)
            print(dumps({"output": str(args.output), "model": report["model"], "train": report["train"],
                "development": report["development"], "threshold": report["threshold"],
                "development_f1": report["development_metrics"]["f1"]}, indent=2))
            return
        if args.command == "evaluate-wdc":
            from .wdc_experiments import evaluate_wdc
            report = evaluate_wdc(args.manifest, model_paths=args.model, split=args.split,
                output=args.output, overlap_policy=args.overlap_policy, measure_memory=args.measure_memory, encoder_path=args.encoder)
            print(f"Results: {args.output}\n")
            print((args.output / "report.md").read_text(encoding="utf-8"))
            return
        if args.command == "train":
            from .training import train_model
            report = train_model(args.manifest, kind=args.model, output=args.output, seed=args.seed,
                                 minimum_precision=args.minimum_precision)
            print(dumps({"output": str(args.output), "model": report["model"], "policy": report["policy"],
                         "train": report["train"], "development": report["development"],
                         "development_metrics": report["development_metrics"]}, indent=2))
            return
        if args.command == "evaluate-model":
            from .model_evaluation import evaluate_model
            report = evaluate_model(args.manifest, model_path=args.model, split=args.split, output=args.output)
            print(dumps({"output": str(args.output), "split": args.split, "sources": report["sources"],
                         "mapping": report["mapping"], "conversion": report["conversion"]}, indent=2))
            if report["conversion"]["oracle"]["row_mismatches"]:
                parser.exit(1, "Docify: oracle conversion differs from labels; inspect row-results.jsonl\n")
            return
        if args.command == "evaluate":
            from .evaluation import run_evaluation
            from subprocess import TimeoutExpired
            try:
                report = run_evaluation(args.manifest, split=args.split, output=args.output, timeout=args.case_timeout)
            except TimeoutExpired:
                parser.exit(2, "Docify: evaluation case exceeded its timeout; no results published\n")
            print(dumps({"output": str(args.output), "split": args.split, "cases": len(report["cases"]),
                         "mapping": report["mapping"], "conversion": report["conversion"]}, indent=2))
            if report["conversion"]["row_mismatches"]:
                parser.exit(1, "Docify: conversion differs from labeled ground truth; inspect row-results.jsonl\n")
            return
        datasets = [parse_file(Path(file).name, Path(file).read_bytes(), f"source_{i}") for i, file in enumerate(args.files, 1)]
        args.output.mkdir(parents=True, exist_ok=True)
        if args.command == "analyze":
            profiles = [profile_dataset(dataset) for dataset in datasets]
            schema = TargetSchema.model_validate_json(args.schema.read_text()) if args.schema else infer_schema(profiles)
            suggestions = suggest_mappings(profiles, schema)
            plan = {"schema": schema.model_dump(), "reviewed": False,
                    "mappings": [{key: item[key] for key in ("dataset_id", "source", "target", "confirmed")} for item in suggestions]}
            (args.output / "profiles.json").write_text(dumps(profiles, indent=2), encoding="utf-8")
            (args.output / "suggestions.json").write_text(dumps(suggestions, indent=2), encoding="utf-8")
            (args.output / "review-plan.json").write_text(dumps(plan, indent=2), encoding="utf-8")
            print(f"Created profiles, mapping evidence, and review-plan.json in {args.output}")
            print("Review the schema and mappings; set confirmed=true for mapped fields and reviewed=true before preview.")
        else:
            plan = ReviewPlan.model_validate_json(args.plan.read_text())
            result = build_preview(datasets, plan)
            for name, data in {"audit": result, "documents": [extended(mongo_document(entry)) for entry in result["accepted"]],
                               "rejected": result["rejected"], "duplicates": result["duplicates"], "validator": result["validator"]}.items():
                (args.output / f"{name}.json").write_text(dumps(data, indent=2), encoding="utf-8")
            print(dumps(result["summary"]))
    except (ValueError, OSError) as error:
        parser.exit(2, f"Docify: {error}\n")


if __name__ == "__main__":
    main()
