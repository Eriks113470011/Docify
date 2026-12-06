"""Pair classification on supplied WDC labels; no row truth or mapping approvals."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import platform
import time
from typing import Literal
import warnings

from pydantic import Field, field_validator, model_validator

from . import __version__
from .evaluation import StrictModel, peak_rss, ratio, strict_json
from .inference import METHODS
from .matching_model import FEATURES, MAX_MODEL_BYTES, Identity, Parameters, digest, score, vector
from .training import export_parameters, publish
from .wdc_data import candidates, collect_pairs, identity, implementation_hash, load_wdc, overlaps


class PairDefinition(StrictModel):
    features: list[str]
    feature_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    archive_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    manifest_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    parameters: Parameters
    threshold: float = Field(ge=0, le=1, allow_inf_nan=False)
    seed: int = Field(ge=0, le=2**32 - 1)
    sklearn_version: str = Field(min_length=1, max_length=64)
    train: list[Identity] = Field(min_length=2, max_length=100)
    development: list[Identity] = Field(min_length=1, max_length=100)
    protocol: Literal["wdc-labeled-pairs-v1"]

    @model_validator(mode="after")
    def valid_provenance(self):
        if self.features != list(FEATURES):
            raise ValueError("Unsupported pair feature names/order")
        train_groups = {c.source_group for c in self.train}
        train_hashes = {h for c in self.train for h in (c.source_sha256, c.schema_sha256)}
        if (train_groups & {c.source_group for c in self.development} or train_hashes &
                {h for c in self.development for h in (c.source_sha256, c.schema_sha256)}):
            raise ValueError("Pair training/development provenance overlaps")
        return self


class PairModel(StrictModel):
    format: Literal["docify.pair-matcher"]
    format_version: Literal[1]
    definition: PairDefinition
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("format_version", mode="before")
    @classmethod
    def integer_version(cls, value):
        if type(value) is not int:
            raise ValueError("Pair model version must be an integer")
        return value


def load_pair_model(path):
    with path.open("rb") as handle:
        raw = handle.read(MAX_MODEL_BYTES + 1)
    if len(raw) > MAX_MODEL_BYTES:
        raise ValueError("Pair model exceeds 2 MiB")
    payload = strict_json(raw)
    model = PairModel.model_validate(payload)
    if model.sha256 != digest(payload["definition"]):
        raise ValueError("Pair model checksum mismatch")
    if model.definition.feature_sha256 != implementation_hash():
        raise ValueError("Pair feature implementation changed; retrain")
    return model


def load_benchmark_model(path):
    with path.open("rb") as handle:
        raw = handle.read(MAX_MODEL_BYTES + 1)
    if len(raw) > MAX_MODEL_BYTES:
        raise ValueError("Benchmark model exceeds 2 MiB")
    payload = strict_json(raw)
    if not isinstance(payload, dict):
        raise ValueError("Benchmark model must be a JSON object")
    if payload.get("format") == "docify.pair-matcher":
        return load_pair_model(path)
    if payload.get("format") == "docify.text-pair-matcher":
        from .text_matching import load_text_model
        return load_text_model(path)
    if payload.get("format") == "docify.semantic-pair-matcher":
        from .semantic_matching import load_semantic_model
        return load_semantic_model(path)
    if payload.get("format") == "docify.measurement-pair-matcher":
        from .measurement_matching import load_measurement_model
        return load_measurement_model(path)
    raise ValueError("Unsupported WDC model format")


def model_kind(model):
    return model.definition.parameters.kind if isinstance(model, PairModel) else model.definition.kind


def score_benchmark_model(cases, entries, model, *, encoder_path=None, details=None):
    if isinstance(model, PairModel):
        return learned_scores(feature_values(cases), model.definition.parameters)
    if model.format == "docify.semantic-pair-matcher":
        from .semantic_matching import semantic_scores
        return semantic_scores(cases, entries, model.definition, encoder_path, details)
    if model.format == "docify.measurement-pair-matcher":
        from .measurement_matching import measurement_scores
        return measurement_scores(cases, entries, model.definition)
    from .text_matching import text_scores
    return text_scores(cases, entries, model.definition)


def pair_metrics(rows):
    # Every row here has an explicit 0/1 annotation. Unknown pairs never enter denominators.
    tp = sum(r["label"] == 1 and r["predicted"] for r in rows)
    fp = sum(r["label"] == 0 and r["predicted"] for r in rows)
    fn = sum(r["label"] == 1 and not r["predicted"] for r in rows)
    tn = len(rows) - tp - fp - fn
    return {"true_positive": tp, "false_positive": fp, "false_negative": fn, "true_negative": tn,
        "accuracy": ratio(tp + tn, len(rows)), "precision": ratio(tp, tp + fp),
        "recall": ratio(tp, tp + fn), "f1": ratio(2 * tp, 2 * tp + fp + fn),
        "labeled_positive_proposals_requiring_review": tp + fp}


def measurements(cases, values, threshold, method):
    rows, rankings = [], []
    unknown, unknown_positive, all_candidates = 0, 0, 0
    for case in cases:
        scores = values[case.spec.table_name]
        all_candidates += len(scores)
        unknown += len(scores) - len(case.labels)
        unknown_positive += sum(value >= threshold for key, value in scores.items() if key not in case.labels)
        order = {i: sorted(range(len(case.right_headers)), key=lambda j: (-scores[i, j], j)) for i in range(len(case.left_headers))}
        for (i, j), label in sorted(case.labels.items()):
            rows.append({"table_pair": case.spec.table_name, "split": case.spec.split, "method": method,
                "source_index": i, "source_header": case.left_headers[i], "target_index": j,
                "target_header": case.right_headers[j], "label": label, "score": scores[i, j],
                "predicted": scores[i, j] >= threshold, "confirmed": False})
            if label:
                rankings.append(order[i].index(j) + 1)
    result = pair_metrics(rows)
    result.update(total_candidate_pairs=all_candidates, labeled_pairs=len(rows), unknown_pairs=unknown,
        unknown_positive_proposals_requiring_review=unknown_positive,
        all_positive_proposals_requiring_review=result["labeled_positive_proposals_requiring_review"] + unknown_positive,
        positive_pair_recall_at_1=ratio(sum(rank <= 1 for rank in rankings), len(rankings)),
        positive_pair_recall_at_3=ratio(sum(rank <= 3 for rank in rankings), len(rankings)))
    return rows, result


def feature_values(cases):
    return {case.spec.table_name: {key: vector(value) for key, value in candidates(case).items()} for case in cases}


def learned_scores(values, parameters):
    cache = {}
    result = {}
    for name, pairs in values.items():
        result[name] = {}
        for key, value in pairs.items():
            features = tuple(value)
            if features not in cache:
                cache[features] = score(parameters, features)
            result[name][key] = cache[features]
    return result


def corpus_summary(cases):
    return {"table_pairs": len(cases), "tables": 2 * len(cases), "instance_rows": sum(c.records for c in cases),
        "labeled_pairs": sum(len(c.labels) for c in cases),
        "positive_labels": sum(sum(c.labels.values()) for c in cases),
        "negative_labels": sum(len(c.labels) - sum(c.labels.values()) for c in cases)}


def code_hashes():
    return {name: hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()
        for name in ("wdc_data.py", "wdc_experiments.py", "inference.py", "matching_model.py", "training.py", "text_matching.py", "text_training.py",
            "semantic_encoder.py", "semantic_matching.py", "semantic_training.py")}


def train_wdc(manifest_path, *, kind, output, seed=42):
    if kind not in {"logistic", "gradient-boosting"} or type(seed) is not int or not 0 <= seed <= 2**32 - 1:
        raise ValueError("Invalid pair model kind or seed")
    if output.exists():
        raise ValueError("Choose a new output directory; existing experiments are never overwritten")
    started = time.perf_counter()
    manifest, manifest_sha, entries = load_wdc(manifest_path)
    train = collect_pairs(manifest, entries, "train")
    development = collect_pairs(manifest, entries, "development")
    train_ids = [identity(c.spec) for c in train]
    if len({c.spec.source.sha256 for c in train}) < 2 or overlaps([c.spec for c in development], train_ids):
        raise ValueError("Pair training needs distinct sources and disjoint development table bytes")
    features = feature_values(train)
    dev_features = feature_values(development)
    x = [features[c.spec.table_name][key] for c in train for key in sorted(c.labels)]
    y = [c.labels[key] for c in train for key in sorted(c.labels)]
    if set(y) != {0, 1} or {v for c in development for v in c.labels.values()} != {0, 1}:
        raise ValueError("Train and development need explicit positive and negative pair labels")
    try:
        import sklearn
        import numpy as np
        from sklearn.ensemble import GradientBoostingClassifier
        from sklearn.linear_model import LogisticRegression
        from sklearn.exceptions import ConvergenceWarning
        from sklearn.utils.class_weight import compute_sample_weight
        from threadpoolctl import threadpool_limits
    except ImportError as error:
        raise ValueError("Training needs: python3 -m pip install -e '.[dev,models]'") from error
    if kind == "logistic":
        estimator = LogisticRegression(C=1., solver="lbfgs", max_iter=1000, random_state=seed)
        hyperparameters = {"C": 1., "solver": "lbfgs", "max_iter": 1000}
    else:
        estimator = GradientBoostingClassifier(n_estimators=60, learning_rate=.1, max_depth=2,
            min_samples_leaf=2, init="zero", random_state=seed)
        hyperparameters = {"n_estimators": 60, "learning_rate": .1, "max_depth": 2, "min_samples_leaf": 2, "init": "zero"}
    before = time.perf_counter()
    with threadpool_limits(limits=1), warnings.catch_warnings():
        warnings.simplefilter("error", ConvergenceWarning)
        try:
            estimator.fit(x, y, sample_weight=compute_sample_weight("balanced", y))
        except ConvergenceWarning as error:
            raise ValueError("Pair model did not converge") from error
        fit_seconds = time.perf_counter() - before
        parameters = export_parameters(estimator, kind)
        parity_x = x + [value for pairs in dev_features.values() for value in pairs.values()]
        difference = float(np.max(np.abs(estimator.predict_proba(parity_x)[:, 1] - np.array([score(parameters, value) for value in parity_x]))))
    if difference > 1e-9:
        raise ValueError("Portable pair model differs from fitted predictions")
    dev_scores = learned_scores(dev_features, parameters)
    trials, best = [], None
    for index in range(21):
        threshold = index / 20
        rows, result = measurements(development, dev_scores, threshold, kind)
        key = (result["f1"]["value"] or 0., result["precision"]["value"] or 0., threshold)
        trials.append({"threshold": threshold, "precision": result["precision"], "recall": result["recall"], "f1": result["f1"]})
        if best is None or key > best[0]:
            best = key, threshold, rows, result
    definition = PairDefinition(features=list(FEATURES), feature_sha256=implementation_hash(),
        archive_sha256=manifest.archive.sha256, manifest_sha256=manifest_sha,
        parameters=parameters, threshold=best[1], seed=seed, sklearn_version=sklearn.__version__,
        train=train_ids, development=[identity(c.spec) for c in development], protocol="wdc-labeled-pairs-v1")
    model = PairModel(format="docify.pair-matcher", format_version=1, definition=definition, sha256=digest(definition.model_dump()))
    encoded = json.dumps(model.model_dump(), ensure_ascii=False, allow_nan=False, indent=2) + "\n"
    if len(encoded.encode()) > MAX_MODEL_BYTES:
        raise ValueError("Pair model exceeds 2 MiB")
    if load_wdc(manifest_path)[1] != manifest_sha:
        raise ValueError("WDC inputs changed during training")
    report = {"format": "docify.wdc-training", "docify_version": __version__, "model": kind,
        "model_sha256": model.sha256, "archive_sha256": manifest.archive.sha256, "manifest_sha256": manifest_sha,
        "train": corpus_summary(train), "development": corpus_summary(development),
        "training_pairs": len(y), "parameters": hyperparameters, "seed": seed,
        "sample_weight": "Balanced binary labeled candidate classes", "implementation_sha256": code_hashes(),
        "threshold": best[1], "selection": "Maximize development labeled-pair F1, then precision, then threshold, on grid 0.00..1.00 step 0.05",
        "development_metrics": best[3], "threshold_trials": trials, "portable_max_abs_error": difference,
        "fit_seconds": fit_seconds, "total_seconds": time.perf_counter() - started, "peak_process_rss_bytes": peak_rss(),
        "environment": {"python": platform.python_version(), "scikit_learn": sklearn.__version__, "numpy": np.__version__},
        "notes": ["Only explicitly labeled train pairs fitted; only development labels selected threshold. Test labels never parsed.",
            "Unknown pairs are excluded from supervised losses and metric denominators, never treated as negative truth.",
            "Target types inferred from target instances, not ground-truth type labels. Existing four signals, no semantic embeddings.",
            "Pairwise decisions can have multiple matches per column. No one-to-one assignment or full source-unmapped accuracy claim.",
            "All proposed pairs require human review. Uncalibrated scores; no row conversion, approved plans or MongoDB writes."]}
    publish(output, {"model.json": encoded, "training-report.json": report,
        "development-pairs.jsonl": "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in best[2]),
        "report.md": f"# WDC pair training\n\nModel: {kind}. Labeled train pairs: {len(y)}. Development-selected threshold: {best[1]}.\n\nSee training-report.json for F1 denominators, partial-label protocol and limits. Test labels were not parsed.\n"})
    return report


def evaluate_wdc(manifest_path, *, model_paths, split, output, overlap_policy="error", measure_memory=False, encoder_path=None):
    if split not in {"development", "test"} or overlap_policy not in {"error", "exclude"}:
        raise ValueError("Choose development/test and error/exclude overlap policy")
    if output.exists():
        raise ValueError("Choose a new output directory; existing experiments are never overwritten")
    if not 1 <= len(model_paths) <= 7:
        raise ValueError("Supply one to seven frozen benchmark models")
    if type(measure_memory) is not bool:
        raise ValueError("Memory measurement flag must be boolean")
    if measure_memory:
        import tracemalloc
    models = [load_benchmark_model(path) for path in model_paths]
    if any(m.format == "docify.measurement-pair-matcher" for m in models):
        raise ValueError("Measurement models require shared capped inputs; use benchmark-external")
    if any(m.format == "docify.semantic-pair-matcher" for m in models):
        if encoder_path is None:
            raise ValueError("Semantic evaluation requires --encoder pointing to prepare-encoder output")
        from .semantic_encoder import verify_encoder
        verify_encoder(encoder_path)
    names = [model_kind(m) for m in models]
    if len(names) != len(set(names)):
        raise ValueError("Compare at most one model of each kind")
    manifest, manifest_sha, entries = load_wdc(manifest_path)
    ids = [i for m in models for i in m.definition.train + (m.definition.development if split == "test" else [])]
    # Baseline evaluation also excludes current official train/development source bytes.
    ids += [identity(c) for c in manifest.cases if c.split == "train" or split == "test" and c.split == "development"]
    selected = [c for c in manifest.cases if c.split == split]
    excluded = overlaps(selected, ids)
    if excluded and (overlap_policy == "error" or split != "test"):
        raise ValueError(f"{len(excluded)} WDC pairs overlap training/selection table bytes or IDs; inspect audit.json; test exclusions require --overlap-policy exclude")
    started = time.perf_counter()
    # Parse selected split labels only after models and the overlap policy are fixed.
    all_cases = collect_pairs(manifest, entries, split)
    cases = [c for c in all_cases if c.spec not in excluded]
    if not cases:
        raise ValueError("No independent WDC pairs remain")
    fields, summaries, timings, memory, memory_seconds, semantic_details = [], {}, {}, {}, {}, {}
    memory_unavailable = measure_memory and tracemalloc.is_tracing()
    for name in [*METHODS, *names]:
        if name in METHODS:
            generate = lambda name=name: {c.spec.table_name: {key: value["score"] for key, value in candidates(c, name).items()} for c in cases}
            threshold = .55
        else:
            model = models[names.index(name)]
            if model.format == "docify.semantic-pair-matcher":
                details = {}
                generate = lambda model=model, details=details: score_benchmark_model(cases, entries, model, encoder_path=encoder_path, details=details)
                semantic_details[name] = details
            else:
                generate = lambda model=model: score_benchmark_model(cases, entries, model)
            threshold = model.definition.threshold
        before = time.perf_counter()
        scores = generate()
        timings[name] = time.perf_counter() - before
        if name in semantic_details:
            # Keep details from the untraced first pass; replay has a fresh session too.
            semantic_details[name] = dict(semantic_details[name])
        if measure_memory and not memory_unavailable:
            before = time.perf_counter()
            tracemalloc.start()
            try:
                replay = generate()
                memory[name] = tracemalloc.get_traced_memory()[1]
                if replay != scores:
                    raise ValueError("Scoring changed during memory replay")
                del replay
            finally:
                tracemalloc.stop()
            memory_seconds[name] = time.perf_counter() - before
        rows, result = measurements(cases, scores, threshold, name)
        fields.extend(rows)
        summaries[name] = {"threshold": threshold, **result}
    if load_wdc(manifest_path)[1] != manifest_sha or any(load_benchmark_model(p).sha256 != m.sha256 for p, m in zip(model_paths, models)):
        raise ValueError("WDC inputs or models changed during evaluation")
    if semantic_details:
        verify_encoder(encoder_path)
    report = {"format": "docify.wdc-evaluation", "docify_version": __version__, "protocol": "wdc-labeled-pairs-v1",
        "split": split, "archive_sha256": manifest.archive.sha256, "manifest_sha256": manifest_sha,
        "models": {model_kind(m): m.sha256 for m in models}, "official_selected_split": corpus_summary(all_cases),
        "model_artifact_bytes": {model_kind(m): p.stat().st_size for p, m in zip(model_paths, models)},
        "implementation_sha256": code_hashes(),
        "evaluated": corpus_summary(cases), "overlap_policy": overlap_policy,
        "excluded_pairs": [{"table_pair": c.table_name, "source_sha256": c.source.sha256, "target_sha256": c.target.sha256,
            "reason": "Training/selection table-byte or pair-ID overlap"} for c in excluded],
        "uses_selection_sources": bool(overlaps([c.spec for c in cases], [i for m in models for i in m.definition.development])),
        "evaluated_case_identities": [identity(c.spec).model_dump() for c in cases],
        "methods": summaries, "prediction_seconds": timings, "python_scoring_peak_allocated_bytes": memory,
        "memory_replay_seconds": memory_seconds, "memory_measurement_requested": measure_memory,
        "memory_measurement_unavailable_existing_trace": memory_unavailable,
        "semantic_encoder_runs": semantic_details,
        "total_seconds": time.perf_counter() - started, "peak_process_rss_bytes": peak_rss(),
        "notes": ["Scores classify only explicit positive/negative benchmark annotations; unlisted pairs remain unknown.",
            "All source/target candidates are ranked. Recall@k is known-positive-pair coverage, not complete source mapping accuracy.",
            "Pair decisions are independent, not a one-to-one matching assignment. Adapted protocol is not a direct reproduction of published baseline scores.",
            "Explicit exclusion creates a cleaned evaluation subset; report it separately from the full official test split.",
            "Only exact byte/group overlap is detected, not semantic/source-family independence.",
            "Target types are inferred; no type accuracy or row-conversion accuracy is measured. All proposals unconfirmed and require review.",
            "Timing covers candidate generation/scoring and excludes shared initial corpus parsing/profiling and metrics. RSS is process lifetime including imports/all methods, not database throughput.",
            "Text scoring additionally reads bounded CSV column text from raw tables; timings include that additional CSV/text preparation. Loaded artifact bytes measure serialized size, not RAM.",
            "Optional tracemalloc replay measures fresh Python allocations inside scoring after corpus/models are loaded. It excludes loaded model state, parsing/profiling and native allocations; it is not total per-model resident memory. Prediction timing uses the preceding untraced pass.",
            "Semantic scoring includes pinned weight verification, CPU session load, bounded text preparation and fresh embeddings per model/pass. No cross-model embedding cache. Encoder substage timings are reported separately; imports may already be warm.",
            "ONNX native allocations are invisible to tracemalloc. For total-process memory comparisons run one model per fresh CLI process and compare peak_process_rss_bytes, including shared data/rules/runtime overhead.",
            "No MongoDB operations, production matcher changes or source data values in the diagnostics."]}
    text = ["# WDC labeled-pair evaluation", "", f"Split: {split}. Evaluated table pairs: {len(cases)}; excluded: {len(excluded)}.", "",
        "| Method | Precision | Recall | F1 | Labeled accuracy |", "| --- | --- | --- | --- | --- |"]
    for name, result in summaries.items():
        def display(key):
            value = result[key]["value"]
            return "n/a" if value is None else f"{value:.3f}"
        text.append(f"| {name} | {display('precision')} | {display('recall')} | {display('f1')} | {display('accuracy')} |")
    text += ["", "Partial labeled-pair protocol; unknown pairs are not negatives. No row conversion is evaluated. Exclusions change the official test population. Read summary.json for denominators, review proposal counts, identities and timing definitions.", ""]
    publish(output, {"summary.json": report, "report.md": "\n".join(text),
        "pair-results.jsonl": "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in fields)})
    return report
