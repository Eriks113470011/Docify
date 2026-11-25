"""One isolated scoring process. No CLI/server imports or database operations."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys
import time
import traceback

from .benchmark_support import MAX_REPORT_BYTES, RssSampler, environment, file_sha, read_json, write_json


def prediction_rows(cases, scores, threshold, method):
    for case in cases:
        for (i, j), value in sorted(scores[case.spec.table_name].items()):
            yield {"table_pair": case.spec.table_name, "split": case.spec.split, "method": method,
                "source_index": i, "source_header": case.left_headers[i], "source_type": case.profiles[i]["inferred_type"],
                "target_index": j, "target_header": case.right_headers[j], "target_type": case.targets[j].fields[0].type,
                "label": case.labels.get((i, j)), "score": float(value), "predicted": value >= threshold, "confirmed": False}


def check_predictions(rows, *, reference=None, output=None):
    from .evaluation import strict_json
    checksum, decisions = hashlib.sha256(), hashlib.sha256()
    maximum_delta, size, count = 0., 0, 0
    old = Path(reference).open("rb") if reference else None
    target = Path(output).open("x", encoding="utf-8") if output else None
    try:
        for row in rows:
            line = json.dumps(row, ensure_ascii=False, allow_nan=False, sort_keys=True) + "\n"
            encoded = line.encode()
            size += len(encoded); count += 1
            if size > MAX_REPORT_BYTES or len(encoded) > 64 * 1024:
                raise ValueError("Candidate diagnostics exceed 64 MiB or the 64 KiB line budget")
            checksum.update(encoded)
            decisions.update(json.dumps({key: value for key, value in row.items() if key != "score"}, sort_keys=True, ensure_ascii=False).encode())
            if old is not None:
                previous = old.readline(64 * 1024 + 1)
                if not previous or len(previous) > 64 * 1024:
                    raise ValueError("Reference predictions have invalid length")
                before = strict_json(previous)
                delta = abs(before["score"] - row["score"])
                if {k: v for k, v in before.items() if k != "score"} != {k: v for k, v in row.items() if k != "score"} or delta > 1e-9:
                    raise ValueError("Predictions/labels/decisions changed between modes or repetitions")
                maximum_delta = max(maximum_delta, delta)
            if target is not None:
                target.write(line)
        if old is not None and old.read(1):
            raise ValueError("Reference prediction count differs")
    finally:
        if old is not None: old.close()
        if target is not None: target.close()
    return {"score_sha256": checksum.hexdigest(), "decision_sha256": decisions.hexdigest(),
        "candidate_rows": count, "maximum_score_delta_from_reference": maximum_delta}


def score_request(request, sampler):
    from .inference import METHODS
    from .wdc_data import candidates, collect_pairs, identity, load_wdc
    from .wdc_experiments import corpus_summary, load_benchmark_model, measurements, model_kind, score_benchmark_model

    started = time.perf_counter()
    if request["mode"] not in {"cold-process", "warm-session"} or request["split"] not in {"development", "test"}:
        raise ValueError("Invalid worker mode or split")
    if type(request["repeats"]) is not int or not 1 <= request["repeats"] <= 20 or type(request["warmups"]) is not int or not 0 <= request["warmups"] <= 5:
        raise ValueError("Invalid worker repetitions")
    if request["mode"] == "cold-process" and (request["repeats"] != 1 or request["warmups"] != 0):
        raise ValueError("Cold scoring needs a new worker for each repetition")
    method = request["method"]
    model, model_sha, model_file_sha = None, None, None
    before = time.perf_counter()
    if request["model_path"] is not None:
        model = load_benchmark_model(Path(request["model_path"]))
        model_sha = model.sha256; model_file_sha = file_sha(request["model_path"])
        if model_kind(model) != method or model_sha != request["model_sha256"] or model_file_sha != request["model_file_sha256"]:
            raise ValueError("Worker model identity differs from the frozen plan")
    elif method not in METHODS:
        raise ValueError("Unknown worker rule method")
    model_read_seconds = time.perf_counter() - before
    before = time.perf_counter()
    manifest, manifest_sha, entries = load_wdc(Path(request["manifest"]))
    if manifest_sha != request["manifest_sha256"] or manifest.archive.sha256 != request["archive_sha256"]:
        raise ValueError("Worker corpus identity differs from the frozen plan")
    corpus_read_seconds = time.perf_counter() - before
    before = time.perf_counter()
    all_cases = collect_pairs(manifest, entries, request["split"])
    selected_names = {c.spec.table_name for c in all_cases}
    if not set(request["excluded_pairs"]) <= selected_names:
        raise ValueError("Worker exclusions do not belong to the selected split")
    cases = [c for c in all_cases if c.spec.table_name not in request["excluded_pairs"]]
    if not cases:
        raise ValueError("No evaluated cases remain")
    profiling_seconds = time.perf_counter() - before
    semantic = model is not None and model.format == "docify.semantic-pair-matcher"
    encoder, encoder_load_seconds = None, None
    if semantic:
        from .semantic_encoder import MiniLMEncoder
        before = time.perf_counter(); encoder = MiniLMEncoder(Path(request["encoder"]))
        encoder_load_seconds = time.perf_counter() - before
    threshold = model.definition.threshold if model is not None else .55

    def generate():
        stages = {}
        if model is None:
            scores = {c.spec.table_name: {key: value["score"] for key, value in candidates(c, method).items()} for c in cases}
        elif not semantic:
            scores = score_benchmark_model(cases, entries, model)
        else:
            from .semantic_matching import case_documents, classifier_scores, feature_matrices
            before = time.perf_counter(); documents, texts = case_documents(cases, entries)
            stages["text_preparation_seconds"] = time.perf_counter() - before
            before = time.perf_counter(); embeddings = encoder.encode(texts)
            stages["embedding_seconds"] = time.perf_counter() - before
            before = time.perf_counter(); features = feature_matrices(cases, documents, embeddings, model.definition.kind)
            scores = classifier_scores(features, model.definition.coefficients, model.definition.intercept)
            stages["feature_and_classifier_seconds"] = time.perf_counter() - before
        return scores, stages

    reference = request.get("reference_predictions")
    for _ in range(request["warmups"]):
        scores, _ = generate()
        if reference:
            check_predictions(prediction_rows(cases, scores, threshold, method), reference=reference)
        del scores
    passes, expected_metrics = [], None
    for index in range(request["repeats"]):
        sampler.reset_window()
        cpu = time.process_time(); before = time.perf_counter()
        scores, stages = generate()
        seconds = time.perf_counter() - before
        cpu_seconds = time.process_time() - cpu
        scoring_rss = sampler.window()
        before = time.perf_counter()
        _, metrics = measurements(cases, scores, threshold, method)
        metrics_seconds = time.perf_counter() - before
        if expected_metrics is not None and metrics != expected_metrics:
            raise ValueError("Metric counts changed during repeated scoring")
        expected_metrics = metrics
        prediction_check = check_predictions(prediction_rows(cases, scores, threshold, method), reference=reference,
            output=request["predictions_output"] if reference is None else None)
        if reference is None:
            reference = request["predictions_output"]
        passes.append({"prediction_seconds": seconds, "prediction_cpu_seconds": cpu_seconds,
            "metrics_seconds": metrics_seconds, "scoring_sampled_peak_rss_bytes": scoring_rss,
            "stages": stages, **prediction_check})
        del scores
    if load_wdc(Path(request["manifest"]))[1] != manifest_sha:
        raise ValueError("Corpus changed during worker scoring")
    if model is not None:
        if load_benchmark_model(Path(request["model_path"])).sha256 != model_sha or file_sha(request["model_path"]) != model_file_sha:
            raise ValueError("Model changed during worker scoring")
    if semantic:
        from .semantic_encoder import verify_encoder
        verify_encoder(Path(request["encoder"]))
    return {"format": "docify.benchmark-worker", "format_version": 1, "method": method, "mode": request["mode"],
        "threshold": threshold, "model_sha256": model_sha, "manifest_sha256": manifest_sha,
        "archive_sha256": manifest.archive.sha256, "official_selected_split": corpus_summary(all_cases),
        "evaluated": corpus_summary(cases), "evaluated_case_identities": [identity(c.spec).model_dump() for c in cases],
        "metrics": expected_metrics, "passes": passes, "warmups": request["warmups"],
        "setup": {"model_read_seconds": model_read_seconds, "corpus_read_seconds": corpus_read_seconds,
            "profiling_seconds": profiling_seconds, "encoder_load_seconds": encoder_load_seconds},
        "encoder": encoder.details if encoder is not None else None, "environment": environment(),
        "worker_body_seconds": time.perf_counter() - started}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--request", type=Path, required=True)
    parser.add_argument("--response", type=Path, required=True)
    args = parser.parse_args()
    sampler = None
    try:
        sampler = RssSampler()
        request = read_json(args.request)
        report = score_request(request, sampler)
        report["memory"] = sampler.finish(); sampler = None
        write_json(args.response, report)
    except Exception as error:
        if sampler is not None:
            try:
                sampler.finish()
            except Exception:
                pass  # Preserve the scoring failure; sampler failures are raised on successful scoring.
        traceback.print_exc()
        parser.exit(2, f"Docify benchmark worker: {error}\n")


if __name__ == "__main__":
    main()
