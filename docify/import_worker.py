"""One cold import-comparison trial; annotations are unavailable to inference."""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
import time
import traceback

from .benchmark_support import RssSampler, file_sha, read_json, write_json
from .engine import extended
from .evaluation import artifact_bytes, strict_json
from .external_resources import configure_offline_nltk, package_identity, verify_resources
from .import_corpus import load_import_manifest, load_truth
from .import_matching import COMA_METHOD, pair_input, profile_refinement, raw_scores, resolve_import_mapping
from .import_workflow import audit_fields, audit_rows, audit_state, import_to_owned_collection, preview_for, projected_state
from .matching_model import digest
from .models import TargetSchema
from .parsers import MAX_BYTES, parse_file
from .wdc_experiments import load_benchmark_model


def execute_trial(request):
    from .import_runner import code_identity, verify_method
    plan, name = request["plan"], request["method"]
    if digest(plan) != request["plan_sha256"] or code_identity() != plan["implementation"]:
        raise ValueError("Import trial plan or implementation changed")
    method = next(m for m in plan["methods"] if m["name"] == name)
    verify_method(method)
    manifest_path = Path(plan["manifest"])
    manifest, manifest_sha = load_import_manifest(manifest_path)
    if manifest_sha != plan["manifest_sha256"]:
        raise ValueError("Import corpus differs from the frozen plan")
    selected = set(plan["cases"])
    cases = [c for c in manifest.cases if c.id in selected]
    model = None
    before = time.perf_counter()
    if method["base"] == COMA_METHOD:
        if verify_resources(plan["resources"]) != plan["resources_sha256"] or package_identity() != plan["external_package"]:
            raise ValueError("External resources or dependency identity changed")
        configure_offline_nltk(plan["resources"])
        import pandas
        import valentine.algorithms
    elif method.get("model"):
        model = load_benchmark_model(Path(method["model"]["path"]))
    setup_seconds = time.perf_counter()-before
    client = None
    if plan["backend"] == "mongodb":
        from .workload_mongo import benchmark_client
        client = benchmark_client()
        journal_dir = Path(request["journal_directory"])
        if journal_dir.exists():
            raise ValueError("Import trial journal directory already exists")
        # Never open the application's configured journal. Every worker gets a
        # fresh benchmark-local journal and both adapters use identical logging.
        os.environ["DOCIFY_STATE_DIR"] = str(journal_dir.resolve())
    results = []
    try:
        for case in cases:
            print("Import case: "+case.id, file=sys.stderr, flush=True)
            started = time.perf_counter()
            dataset = parse_file(case.source.path, artifact_bytes(manifest_path.parent, case.source, MAX_BYTES), "benchmark_source")
            reference = parse_file(case.reference.path, artifact_bytes(manifest_path.parent, case.reference, MAX_BYTES), "benchmark_reference")
            schema = TargetSchema.model_validate(strict_json(artifact_bytes(manifest_path.parent, case.schema_file, 2*1024*1024)))
            if not schema.record_key:
                raise ValueError("Import comparison requires a record key")
            if len(dataset.records) != case.records:
                raise ValueError("Import case row count differs")
            parsed = time.perf_counter()
            pair, entries, _ = pair_input(case.id, dataset, reference, schema, plan["sample_rows"])
            profiled = time.perf_counter()
            scores = raw_scores(pair, entries, schema, method["base"], resources=plan["resources"], model=model,
                encoder=plan.get("encoder"))
            scored = time.perf_counter()
            refinements = []
            if method["profile_refinement"]:
                scores, refinements = profile_refinement(pair, entries, schema, scores)
            decisions = resolve_import_mapping(pair, scores, method["threshold"])
            resolved = time.perf_counter()
            automatic = preview_for(dataset, schema, {d["source"]: d["target"] for d in decisions})
            previewed = time.perf_counter()
            # Strict stage boundary: no labels, initial-state oracle or final-state
            # oracle have been parsed before all unassisted decisions are saved.
            inference_identity = digest({"decisions": decisions, "preview_counts": automatic["summary"]})
            labels = load_truth(manifest_path.parent, case, dataset, schema)
            mapping, field_rows = audit_fields(decisions, labels)
            automatic_audit, automatic_rows = audit_rows(dataset, automatic, labels)
            before = time.perf_counter()
            reviewed = preview_for(dataset, schema, {f.source: f.target for f in labels.fields})
            reviewed_preview_seconds = time.perf_counter()-before
            reviewed_audit, reviewed_rows = audit_rows(dataset, reviewed, labels)
            initial = strict_json(artifact_bytes(manifest_path.parent, case.initial, 20*1024*1024))
            expected = strict_json(artifact_bytes(manifest_path.parent, case.final, 20*1024*1024))
            if not isinstance(initial, list) or not isinstance(expected, list):
                raise ValueError("Import business states must be document arrays")
            states = {"automatic": audit_state(projected_state(initial, automatic), expected, schema.record_key),
                "reviewed": audit_state(projected_state(initial, reviewed), expected, schema.record_key)}
            mongo, owned = None, None
            if client is not None:
                from .import_mongo import ImportDatabase
                owned = ImportDatabase(client, schema, initial)
                print("Owned import benchmark database: "+owned.name, file=sys.stderr, flush=True)
                try:
                    seed_start = time.perf_counter(); db = owned.claim(); seed_seconds = time.perf_counter()-seed_start
                    mongo = {"database": owned.name, "seed_seconds": seed_seconds, "arms": {}}
                    for arm, preview in (("automatic", automatic), ("reviewed", reviewed)):
                        before = time.perf_counter()
                        writes = import_to_owned_collection(preview, db[arm], batch_size=plan["batch_size"], journal=True,
                            unique_check_mode=plan.get("unique_check_mode", "row-wise"))
                        seconds = time.perf_counter()-before
                        facts = audit_state(list(db[arm].find({}, {"_id": 0, "__docify": 0})), expected, schema.record_key)
                        repeat_start = time.perf_counter()
                        replay = import_to_owned_collection(preview, db[arm], batch_size=plan["batch_size"], journal=True,
                            unique_check_mode=plan.get("unique_check_mode", "row-wise"))
                        replay_seconds = time.perf_counter()-repeat_start
                        replay_facts = audit_state(list(db[arm].find({}, {"_id": 0, "__docify": 0})), expected, schema.record_key)
                        if replay["attempted"] or facts != replay_facts:
                            raise ValueError("Reviewed importer changed business facts on an unchanged replay")
                        mongo["arms"][arm] = {"application_compare_check_write_seconds": seconds, "write_report": writes,
                            "facts": facts, "replay_seconds": replay_seconds, "replay_write_report": replay}
                    mongo["server"] = {k: client.server_info().get(k) for k in ("version", "gitVersion")}
                finally:
                    cleanup = owned.cleanup()
                    if mongo is not None: mongo["cleanup"] = cleanup
            if reviewed_audit["mismatched_rows"] or not states["reviewed"]["correct"] or (mongo and not mongo["arms"]["reviewed"]["facts"]["correct"]):
                raise ValueError("Oracle-reviewed shared pipeline differs from independently supplied business truth")
            timing = {"parse_seconds": parsed-started, "profile_seconds": profiled-parsed,
                "matching_seconds": scored-profiled, "resolution_seconds": resolved-scored,
                "automatic_preview_seconds": previewed-resolved, "automatic_machine_pipeline_seconds": previewed-started,
                "oracle_reviewed_preview_seconds": reviewed_preview_seconds,
                "reviewed_machine_pipeline_seconds": resolved-started+reviewed_preview_seconds+
                    (mongo["arms"]["reviewed"]["application_compare_check_write_seconds"] if mongo else 0.)}
            results.append({"case": case.id, "source_group": case.source_group, "domain": case.domain,
                "variant": case.variant, "representation": case.representation, "scenario": case.scenario,
                "records": case.records, "mapping": mapping, "fields": field_rows,
                "decisions": decisions, "refinement": refinements, "inference_sha256": inference_identity,
                "automatic": automatic_audit, "reviewed": reviewed_audit, "projected_states": states,
                "row_errors": {"automatic": [r for r in automatic_rows if not r["correct"]][:50],
                    "reviewed": [r for r in reviewed_rows if not r["correct"]][:50]},
                "timing": timing, "mongodb": mongo})
        if load_import_manifest(manifest_path)[1] != manifest_sha or code_identity() != plan["implementation"]:
            raise ValueError("Import inputs or implementation changed during trial")
        verify_method(method)
        if method["base"] == COMA_METHOD and (verify_resources(plan["resources"]) != plan["resources_sha256"] or package_identity() != plan["external_package"]):
            raise ValueError("External dependencies changed during import trial")
        return {"format": "docify.import-trial", "plan_sha256": request["plan_sha256"], "method": name,
            "trial": request["trial"], "matcher_setup_seconds": setup_seconds, "cases": results,
            "outcomes_sha256": digest([{k: r[k] for k in ("case", "mapping", "fields", "inference_sha256", "automatic", "reviewed", "projected_states")} for r in results])}
    finally:
        if client is not None: client.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--request", type=Path, required=True)
    parser.add_argument("--response", type=Path, required=True)
    args = parser.parse_args()
    sampler = RssSampler()
    try:
        report = execute_trial(read_json(args.request))
        report["memory"] = sampler.finish()
        write_json(args.response, report)
    except BaseException:
        sampler.finish()
        traceback.print_exc()
        raise


if __name__ == "__main__": main()
