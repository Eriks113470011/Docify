"""Fit optional classical matchers offline; production mappings stay rule-based."""
from __future__ import annotations

import json
import math
from pathlib import Path
import platform
import time
import warnings

from . import __version__
from .evaluation import load_manifest, peak_rss
from .matching_data import collect, field_rows, metrics, source_summary, training_pairs
from .matching_model import (Definition, FEATURES, MAX_MODEL_BYTES, Parameters, Policy, Provenance,
    feature_hash, predict_mappings, score, seal)


def publish(output: Path, files: dict):
    if output.exists():
        raise ValueError("Choose a new output directory; existing experiments are never overwritten")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.mkdir(mode=0o700)
    for name, value in files.items():
        text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2) + "\n"
        (output / name).write_text(text, encoding="utf-8")


def export_parameters(estimator, kind):
    if kind == "logistic":
        return Parameters(kind=kind, coefficients=estimator.coef_[0].tolist(), intercept=float(estimator.intercept_[0]))
    trees = []
    for stage in estimator.estimators_:
        tree = stage[0].tree_
        trees.append([{"left": int(tree.children_left[i]), "right": int(tree.children_right[i]),
            "feature": int(tree.feature[i]), "threshold": float(tree.threshold[i]), "value": float(tree.value[i, 0, 0])}
            for i in range(tree.node_count)])
    return Parameters(kind=kind, trees=trees, learning_rate=float(estimator.learning_rate))


def choose_policy(definition, development, minimum_precision):
    best = None
    cache = {}
    trials = []
    for index in range(21):
        policy = Policy(threshold=index / 20)
        candidate = definition.model_copy(update={"policy": policy})
        rows = [row for case in development for row in field_rows(case,
            predict_mappings([case.profile], case.schema, candidate, score_cache=cache), "learned")]
        values = metrics(rows)
        precision = values["high_confidence_precision"]
        coverage = values["high_confidence_coverage"]
        trials.append({"threshold": policy.threshold, "precision": precision, "coverage": coverage})
        if precision["denominator"] and precision["value"] >= minimum_precision:
            # Maximize trusted coverage, then mapping accuracy, then the more conservative cutoff.
            key = (coverage["numerator"], values["mapping_accuracy"]["numerator"], policy.threshold)
            if best is None or key > best[0]:
                best = (key, policy, rows, values)
    if best is None:
        policy = Policy(threshold=1.0, review_only=True)
        candidate = definition.model_copy(update={"policy": policy})
        rows = [row for case in development for row in field_rows(case,
            predict_mappings([case.profile], case.schema, candidate, score_cache=cache), "learned")]
        return policy, rows, metrics(rows), trials
    return best[1], best[2], best[3], trials


def train_model(manifest_path: Path, *, kind: str, output: Path, seed=42, minimum_precision=0.95):
    if kind not in {"logistic", "gradient-boosting"}:
        raise ValueError("Choose logistic or gradient-boosting")
    if (type(seed) is not int or not 0 <= seed <= 2**32 - 1 or type(minimum_precision) not in (int, float)
            or not math.isfinite(minimum_precision) or not 0 < minimum_precision <= 1):
        raise ValueError("Invalid seed or minimum precision")
    if output.exists():
        raise ValueError("Choose a new output directory; existing experiments are never overwritten")
    path = manifest_path.resolve()
    manifest, manifest_sha = load_manifest(path)
    train_specs = [case for case in manifest.cases if case.split == "train"]
    dev_specs = [case for case in manifest.cases if case.split == "development"]
    if not train_specs or not dev_specs:
        raise ValueError("Training requires train and development cases; a development-only NASDAQ pilot cannot train a model")
    if len({c.source_group for c in train_specs}) < 2 or len({c.source.sha256 for c in train_specs}) < 2:
        raise ValueError("Training requires at least two training source groups with distinct source bytes")
    start = time.perf_counter()
    train = collect(path.parent, train_specs)
    development = collect(path.parent, dev_specs)
    for label, cases in (("train", train), ("development", development)):
        if not any(field.target is None for case in cases for field in case.labels.fields):
            raise ValueError(f"The {label} split needs an explicitly unmapped field to exercise abstention")
    x, y = training_pairs(train)
    if set(y) != {0, 1}:
        raise ValueError("Training requires positive matches and negative candidate pairs")
    try:
        import sklearn
        import numpy as np
        from sklearn.ensemble import GradientBoostingClassifier
        from sklearn.exceptions import ConvergenceWarning
        from sklearn.linear_model import LogisticRegression
        from sklearn.utils.class_weight import compute_sample_weight
        from threadpoolctl import threadpool_limits
    except ImportError as error:
        raise ValueError("Training needs optional dependencies: python3 -m pip install -e '.[dev,models]'") from error
    weights = compute_sample_weight("balanced", y)
    if kind == "logistic":
        estimator = LogisticRegression(C=1.0, solver="lbfgs", max_iter=1000, random_state=seed)
        parameters = {"C": 1.0, "solver": "lbfgs", "max_iter": 1000}
    else:
        estimator = GradientBoostingClassifier(n_estimators=60, learning_rate=0.1, max_depth=2,
            min_samples_leaf=2, init="zero", random_state=seed)
        parameters = {"n_estimators": 60, "learning_rate": 0.1, "max_depth": 2, "min_samples_leaf": 2, "init": "zero"}
    before_fit = time.perf_counter()
    with threadpool_limits(limits=1), warnings.catch_warnings():
        warnings.simplefilter("error", ConvergenceWarning)
        try:
            estimator.fit(x, y, sample_weight=weights)
        except ConvergenceWarning as error:
            raise ValueError("Training did not converge; inspect the corpus") from error
    fitted = time.perf_counter() - before_fit
    provenance = Provenance(manifest_sha256=manifest_sha, seed=seed, sklearn_version=sklearn.__version__,
        minimum_precision=minimum_precision, train=[c.identity for c in train], development=[c.identity for c in development])
    definition = Definition(features=list(FEATURES), feature_sha256=feature_hash(), parameters=export_parameters(estimator, kind),
        policy=Policy(threshold=0.5), provenance=provenance)
    # Check the portable representation against the fitted estimator on both input splits.
    dev_x, _ = training_pairs(development)
    parity_x = x + dev_x
    with threadpool_limits(limits=1):
        reference = estimator.predict_proba(parity_x)[:, 1]
    difference = float(np.max(np.abs(reference - np.array([score(definition.parameters, values) for values in parity_x]))))
    if difference > 1e-9:
        raise ValueError("Portable model predictions differ from the fitted estimator")
    policy, rows, values, trials = choose_policy(definition, development, minimum_precision)
    definition = definition.model_copy(update={"policy": policy})
    model = seal(definition)
    encoded = json.dumps(model, ensure_ascii=False, allow_nan=False, indent=2) + "\n"
    if len(encoded.encode()) > MAX_MODEL_BYTES:
        raise ValueError("Exported model exceeds 2 MiB")
    _, final_sha = load_manifest(path)
    if final_sha != manifest_sha:
        raise ValueError("Corpus manifest changed during training")
    report = {"format": "docify.training-report", "format_version": 1, "docify_version": __version__,
        "model": kind, "model_sha256": model["sha256"], "manifest_sha256": manifest_sha, "seed": seed,
        "train": source_summary(train), "development": source_summary(development),
        "training_pairs": {"positive": sum(y), "negative": len(y) - sum(y), "total": len(y)},
        "parameters": parameters, "sample_weight": "Balanced binary candidate classes", "policy": policy.model_dump(),
        "development_metrics": values, "threshold_trials": trials, "portable_max_abs_error": difference,
        "fit_seconds": fitted, "total_seconds": time.perf_counter() - start, "peak_process_rss_bytes": peak_rss(),
        "environment": {"python": platform.python_version(), "scikit_learn": sklearn.__version__, "numpy": np.__version__},
        "notes": ["Parameters fitted on train only; threshold selected on development only; test labels never parsed.",
            "All manifest artifact hashes are verified, including unselected splits, to check identities.",
            "Scores are uncalibrated; development precision is an observed selection result, not a guarantee on unseen data.",
            "Synthetic fixtures demonstrate engineering behavior, not research generalization.",
            "No MongoDB operations, interface mapping changes or approvals. JSON checksums detect accidental changes, not authorship."]}
    summary = (f"# Docify training\n\nModel: {kind}. Seed: {seed}.\n\n"
        f"Training: {len(train)} cases; {len(y)} candidate pairs. Development: {len(development)} cases.\n\n"
        f"Selected threshold: {policy.threshold}; review-only fallback: {policy.review_only}.\n\n"
        "Read training-report.json for precision/coverage denominators, identities, parameters and limits. "
        "This model only generates unconfirmed offline suggestions. Synthetic results are not research accuracy evidence.\n")
    publish(output, {"model.json": encoded, "training-report.json": report, "report.md": summary,
        "development-fields.jsonl": "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)})
    return report
