"""Frozen MiniLM features, train-only logistic head, development-only threshold."""
from __future__ import annotations

import json
import platform
import time
import warnings

from . import __version__
from .evaluation import peak_rss
from .matching_model import MAX_MODEL_BYTES, digest
from .semantic_encoder import MiniLMEncoder, encoder_identity, verify_encoder
from .semantic_matching import (SEMANTIC_KINDS, SemanticDefinition, SemanticModel, case_documents,
    classifier_scores, feature_matrices, feature_names, semantic_feature_hash)
from .training import publish
from .wdc_data import collect_pairs, identity, load_wdc, overlaps
from .wdc_experiments import code_hashes, corpus_summary, measurements


def train_semantic_wdc(manifest_path, *, kind, encoder_path, output, seed=42):
    if kind not in SEMANTIC_KINDS or type(seed) is not int or not 0 <= seed <= 2**32 - 1:
        raise ValueError("Invalid semantic kind or seed")
    if output.exists():
        raise ValueError("Choose a new output directory; existing experiments are never overwritten")
    started = time.perf_counter()
    manifest, manifest_sha, entries = load_wdc(manifest_path)
    train = collect_pairs(manifest, entries, "train")
    development = collect_pairs(manifest, entries, "development")
    train_ids = [identity(c.spec) for c in train]
    if len({c.spec.source.sha256 for c in train}) < 2 or overlaps([c.spec for c in development], train_ids):
        raise ValueError("Semantic training needs distinct sources and disjoint development table bytes")
    y = [c.labels[key] for c in train for key in sorted(c.labels)]
    if set(y) != {0, 1} or {v for c in development for v in c.labels.values()} != {0, 1}:
        raise ValueError("Train/development need explicit positive and negative pair labels")
    try:
        import numpy as np
        import sklearn
        from sklearn.exceptions import ConvergenceWarning
        from sklearn.linear_model import LogisticRegression
        from sklearn.utils.class_weight import compute_sample_weight
        from threadpoolctl import threadpool_limits
    except ImportError as error:
        raise ValueError("Semantic training needs: python3 -m pip install -e '.[dev,models,semantic]'") from error
    encoder = MiniLMEncoder(encoder_path)
    matrices = []
    for cases in (train, development):
        documents, texts = case_documents(cases, entries)
        embeddings = encoder.encode(texts)
        matrices.append(feature_matrices(cases, documents, embeddings, kind))
    train_features, dev_features = matrices
    x = [train_features[c.spec.table_name][key] for c in train for key in sorted(c.labels)]
    estimator = LogisticRegression(C=1., solver="lbfgs", max_iter=1000, random_state=seed)
    before = time.perf_counter()
    with threadpool_limits(limits=1), warnings.catch_warnings():
        warnings.simplefilter("error", ConvergenceWarning)
        try:
            estimator.fit(x, y, sample_weight=compute_sample_weight("balanced", y))
        except ConvergenceWarning as error:
            raise ValueError("Semantic classifier did not converge") from error
        coefficients, intercept = estimator.coef_[0].tolist(), float(estimator.intercept_[0])
        dev_scores = classifier_scores(dev_features, coefficients, intercept)
        train_scores = classifier_scores(train_features, coefficients, intercept)
        parity_x = [value for features in matrices for pairs in features.values() for value in pairs.values()]
        portable = [value for scores in (train_scores, dev_scores) for pairs in scores.values() for value in pairs.values()]
        difference = float(np.max(np.abs(estimator.predict_proba(parity_x)[:, 1] - np.array(portable))))
    if difference > 1e-9:
        raise ValueError("Exported semantic classifier differs from fitted predictions")
    fit_seconds = time.perf_counter() - before
    best, trials = None, []
    for index in range(21):
        threshold = index / 20
        rows, metrics = measurements(development, dev_scores, threshold, kind)
        key = metrics["f1"]["value"] or 0., metrics["precision"]["value"] or 0., threshold
        trials.append({"threshold": threshold, "precision": metrics["precision"], "recall": metrics["recall"], "f1": metrics["f1"]})
        if best is None or key > best[0]:
            best = key, threshold, rows, metrics
    definition = SemanticDefinition(kind=kind, features=feature_names(kind), feature_sha256=semantic_feature_hash(),
        encoder=encoder_identity(), archive_sha256=manifest.archive.sha256, manifest_sha256=manifest_sha,
        coefficients=coefficients, intercept=intercept, threshold=best[1], seed=seed, sklearn_version=sklearn.__version__,
        train=train_ids, development=[identity(c.spec) for c in development], protocol="wdc-labeled-pairs-v1")
    model = SemanticModel(format="docify.semantic-pair-matcher", format_version=1, definition=definition, sha256=digest(definition.model_dump()))
    encoded = json.dumps(model.model_dump(), ensure_ascii=False, allow_nan=False, indent=2) + "\n"
    if len(encoded.encode()) > MAX_MODEL_BYTES:
        raise ValueError("Semantic classifier exceeds 2 MiB")
    if load_wdc(manifest_path)[1] != manifest_sha:
        raise ValueError("WDC inputs changed during semantic training")
    verify_encoder(encoder_path)
    report = {"format": "docify.semantic-training", "docify_version": __version__, "model": kind,
        "model_sha256": model.sha256, "archive_sha256": manifest.archive.sha256, "manifest_sha256": manifest_sha,
        "train": corpus_summary(train), "development": corpus_summary(development), "training_pairs": len(y),
        "features": definition.features, "threshold": best[1], "development_metrics": best[3], "threshold_trials": trials,
        "selection": "Maximize development labeled-pair F1, then precision, then threshold, grid 0..1 step 0.05",
        "parameters": {"C": 1., "solver": "lbfgs", "max_iter": 1000, "sample_weight": "balanced binary train classes",
            "encoder_frozen": True, "value_samples": 20, "value_char_limit": 160, "column_char_limit": 4096},
        "encoder": encoder.details, "seed": seed, "portable_probability_max_abs_error": difference,
        "fit_seconds": fit_seconds, "total_seconds": time.perf_counter() - started, "peak_process_rss_bytes": peak_rss(),
        "environment": {"python": platform.python_version(), "scikit_learn": sklearn.__version__, "numpy": np.__version__},
        "implementation_sha256": code_hashes(),
        "notes": ["Encoder weights/tokenizer frozen from public pretraining; only logistic head fits explicit train labels. No transformer fine-tuning.",
            "Train/development embeddings are fixed forward passes with no corpus fitting, whitening or vocabulary adaptation. Development labels select threshold only. Test labels never parsed.",
            "Pretraining corpus overlap with WDC is unknown. Exact byte/group checks do not prove semantic independence.",
            "Unknown pairs never count as negatives. Pair decisions independent; all proposals need human review.",
            "Input text stays local during encoding. No raw values/embeddings in classifier or reports; pair diagnostics contain headers.",
            "Uncalibrated scores, no row-conversion truth, MongoDB writes or production model integration."]}
    publish(output, {"model.json": encoded, "training-report.json": report,
        "development-pairs.jsonl": "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in best[2]),
        "report.md": f"# WDC semantic matcher\n\nModel: {kind}. Frozen MiniLM; supervised logistic head only. Development threshold: {best[1]}.\n\nSee training-report.json for denominators, encoder identity, timing and limitations.\n"})
    return report
