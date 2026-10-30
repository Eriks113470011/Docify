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
