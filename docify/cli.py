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
