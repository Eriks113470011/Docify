"""One isolated external-comparison worker. No database connection or writes."""
from __future__ import annotations

import argparse
from contextlib import nullcontext
import json
from pathlib import Path
import time
import traceback

from .benchmark_support import MAX_REPORT_BYTES, RssSampler, environment, file_sha, read_json, write_json
from .external_matching import external_scores, prediction_rows, sampled_entries, summarize
from .external_resources import configure_offline_nltk, package_identity, verify_resources
from .external_solver import configured_cbc
from .matching_model import digest
from .wdc_data import collect_pairs, load_wdc
from .wdc_experiments import corpus_summary, load_benchmark_model, model_kind, score_benchmark_model


def check_rows(rows, reference=None):
    if reference is None:
        return 0.
    if len(rows) != len(reference):
        raise ValueError("Repeated candidate population changed")
    maximum = 0.
    for before, after in zip(reference, rows):
        if {k: v for k, v in before.items() if k != "score"} != {k: v for k, v in after.items() if k != "score"}:
            raise ValueError("Repeated proposals, labels or identities changed")
        if (before["score"] is None) != (after["score"] is None):
            raise ValueError("Repeated score availability changed")
        if before["score"] is not None:
            maximum = max(maximum, abs(before["score"] - after["score"]))
    if maximum > 1e-9:
        raise ValueError("Repeated matching scores changed")
    return maximum


def score_request(request, sampler):
    if digest(request["plan"]) != request["plan_sha256"]:
        raise ValueError("Worker plan checksum mismatch")
    context = (configured_cbc(request["plan"]["cbc_solver"])
        if request["method"] == "valentine-distribution" else nullcontext())
    with context:
        return _score_request(request, sampler)


def _score_request(request, sampler):
    plan, method = request["plan"], request["method"]
    if digest(plan) != request["plan_sha256"]:
        raise ValueError("Worker plan checksum mismatch")
    spec = next((s for s in plan["methods"] if s["name"] == method), None)
    if spec is None:
        raise ValueError("Unknown frozen worker method")
    started = time.perf_counter()
    manifest, manifest_sha, entries = load_wdc(Path(plan["manifest"]))
    if manifest_sha != plan["manifest_sha256"] or manifest.archive.sha256 != plan["archive_sha256"]:
        raise ValueError("Worker corpus differs from frozen plan")
    entries, inventory = sampled_entries(manifest, entries, plan["split"], plan["excluded_pairs"], plan["sample_rows"])
    if inventory != plan["sampled_inputs"]:
        raise ValueError("Shared sampled inputs differ from frozen plan")
    cases = [c for c in collect_pairs(manifest, entries, plan["split"]) if c.spec.table_name not in plan["excluded_pairs"]]
    common_setup = time.perf_counter() - started
    before = time.perf_counter()
    model, encoder = None, None
    if spec["type"] == "external":
        if verify_resources(plan["resources"]) != plan["resources_sha256"] or package_identity() != plan["package"]:
            raise ValueError("Worker external dependencies differ from frozen plan")
        configure_offline_nltk(plan["resources"])
        import pandas
        import valentine.algorithms
    else:
        model = load_benchmark_model(Path(spec["model"]["path"]))
        if (model.sha256 != spec["model"]["definition_sha256"] or model_kind(model) != method or
                file_sha(spec["model"]["path"]) != spec["model"]["file_sha256"]):
            raise ValueError("Worker frozen model changed")
        if model.format == "docify.semantic-pair-matcher":
            from .semantic_encoder import MiniLMEncoder, verify_encoder
            if verify_encoder(Path(plan["encoder"])) != plan["encoder_identity"]:
                raise ValueError("Worker encoder differs from frozen plan")
            encoder = MiniLMEncoder(Path(plan["encoder"]))
    method_setup = time.perf_counter() - before

    def generate():
        if model is None:
            return external_scores(cases, entries, method, plan["resources"])
        if encoder is None:
            return score_benchmark_model(cases, entries, model)
        from .semantic_matching import case_documents, classifier_scores, feature_matrices
        documents, texts = case_documents(cases, entries)
        embeddings = encoder.encode(texts)
        return classifier_scores(feature_matrices(cases, documents, embeddings, model.definition.kind),
            model.definition.coefficients, model.definition.intercept)

    def canonical(scores):
        return list(prediction_rows(cases, scores, method=method, threshold=spec["threshold"]))

    reference = read_json(Path(request["reference"]), MAX_REPORT_BYTES) if request["reference"] else None
    for _ in range(request["warmups"]):
        check_rows(canonical(generate()), reference)
    passes, expected_metrics = [], None
    for _ in range(request["repeats"]):
        sampler.reset_window()
        cpu, before = time.process_time(), time.perf_counter()
        values = generate()
        seconds, cpu_seconds = time.perf_counter() - before, time.process_time() - cpu
        scoring_rss = sampler.window()
        rows = canonical(values)
        metrics = summarize(rows)
        delta = check_rows(rows, reference)
        if reference is None:
            reference = rows
            if len(json.dumps(rows, ensure_ascii=False, allow_nan=False).encode()) > MAX_REPORT_BYTES:
                raise ValueError("Worker candidate evidence exceeds 64 MiB")
            write_json(Path(request["predictions_output"]), rows)
        if expected_metrics is not None and metrics != expected_metrics:
            raise ValueError("Repeated metric counts changed")
        expected_metrics = metrics
        passes.append({"matching_seconds": seconds, "matching_cpu_seconds": cpu_seconds,
            "scoring_sampled_peak_rss_bytes": scoring_rss, "maximum_score_delta": delta})
        del values, rows
    if model is not None and (load_benchmark_model(Path(spec["model"]["path"])).sha256 != model.sha256 or
            file_sha(spec["model"]["path"]) != spec["model"]["file_sha256"]):
        raise ValueError("Frozen model changed during worker execution")
    if model is None and (verify_resources(plan["resources"]) != plan["resources_sha256"] or package_identity() != plan["package"]):
        raise ValueError("External dependencies changed during worker execution")
    if load_wdc(Path(plan["manifest"]))[1] != manifest_sha:
        raise ValueError("Corpus changed during worker execution")
    return {"format": "docify.external-worker", "method": method, "plan_sha256": request["plan_sha256"],
        "evaluated": corpus_summary(cases), "metrics": expected_metrics, "passes": passes,
        "setup": {"common_seconds": common_setup, "method_seconds": method_setup}, "environment": environment()}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--request", type=Path, required=True)
    parser.add_argument("--response", type=Path, required=True)
    args = parser.parse_args()
    sampler = None
    try:
        sampler = RssSampler()
        report = score_request(read_json(args.request), sampler)
        report["memory"] = sampler.finish()
        sampler = None
        write_json(args.response, report)
    except Exception as error:
        if sampler is not None:
            sampler.finish()
        traceback.print_exc()
        parser.exit(2, f"Docify external worker: {error}\n")


if __name__ == "__main__":
    main()
