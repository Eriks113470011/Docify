"""One declared train-only fit per ablation; development selects thresholds."""
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import time
import warnings

from . import __version__
from .benchmark_support import file_sha, write_json
from .external_matching import sampled_entries
from .matching_model import MAX_MODEL_BYTES, digest
from .measurement_matching import KINDS, MeasurementDefinition, MeasurementModel, feature_hash, feature_names, measurement_matrices
from .text_matching import linear_score, load_text_model, text_scores
from .training import publish
from .wdc_data import collect_pairs, identity, load_wdc, overlaps
from .wdc_experiments import corpus_summary, measurements


def train_measurements(manifest_path, *, base_model_path, output, sample_rows=20, seed=42):
    output, manifest_path, base_model_path = Path(output), Path(manifest_path), Path(base_model_path)
    if output.exists():
        raise ValueError("Choose a new experiment directory; existing models are never overwritten")
    if type(sample_rows) is not int or not 1 <= sample_rows <= 1000 or type(seed) is not int or not 0 <= seed <= 2**32 - 1:
        raise ValueError("Invalid shared sample rows or seed")
    manifest, manifest_sha, entries = load_wdc(manifest_path)
    base, base_file_sha = load_text_model(base_model_path), file_sha(base_model_path)
    if base.definition.kind != "tfidf" or base.definition.archive_sha256 != manifest.archive.sha256:
        raise ValueError("Use the frozen plain TF-IDF model from the same corpus")
    specs = {split: [c for c in manifest.cases if c.split == split] for split in ("train", "development")}
    ids = {split: [identity(c) for c in own] for split, own in specs.items()}
    order = lambda own: sorted((i.model_dump() for i in own), key=lambda i: i["case_id"])
    if (order(ids["train"]) != order(base.definition.train) or order(ids["development"]) != order(base.definition.development) or
            overlaps(specs["development"], ids["train"])):
        raise ValueError("Frozen vocabulary provenance differs or train/development overlap")
    sampled = {}
    for split in specs:
        entries, sampled[split] = sampled_entries(manifest, entries, split, [], sample_rows)
    implementation = {name: file_sha(Path(__file__).with_name(name)) for name in
        ("measurement_features.py", "measurement_matching.py", "measurement_training.py")}
    plan = {"format": "docify.measurement-design", "format_version": 1, "created_at": datetime.now(timezone.utc).isoformat(),
        "docify_version": __version__, "manifest_sha256": manifest_sha, "archive_sha256": manifest.archive.sha256,
        "base_model_sha256": base.sha256, "base_file_sha256": base_file_sha, "feature_sha256": feature_hash(),
        "implementation_sha256": implementation, "kinds": list(KINDS), "features": {kind: feature_names(kind) for kind in KINDS},
        "sample_rows": sample_rows, "sampled_inputs": sampled, "seed": seed,
        "fit": {"classifier": "logistic regression", "C": 1., "solver": "lbfgs", "max_iter": 1000, "weighting": "balanced train labels"},
        "selection": "For each fixed ablation, maximize development micro-F1, then precision, then threshold; grid 0..1 step 0.05",
        "vocabulary": "Reuse frozen train-only word/character vocabulary and IDF; do not refit vocabulary or reuse old classifier weights",
        "scope": "Designed after inspecting development errors. No independent improvement claim. No test labels parsed, hard vetoes, unit conversion or exception mappings."}
    output.mkdir(parents=True, mode=0o700)
    write_json(output / "feature-design.json", {"definition": plan, "sha256": digest(plan)})
    write_json(output / "run-state.json", {"status": "running", "design_sha256": digest(plan)})
    try:
        import numpy as np
        import sklearn
        from sklearn.exceptions import ConvergenceWarning
        from sklearn.linear_model import LogisticRegression
        from sklearn.utils.class_weight import compute_sample_weight
        from threadpoolctl import threadpool_limits
        started = time.perf_counter()
        train, dev = (collect_pairs(manifest, entries, split) for split in ("train", "development"))
        if any({v for c in own for v in c.labels.values()} != {0, 1} for own in (train, dev)):
            raise ValueError("Training and development need explicit positive and negative labels")
        reports = {}
        for kind in KINDS:
            before = time.perf_counter()
            train_features = measurement_matrices(train, entries, base, kind, sample_rows)
            dev_features = measurement_matrices(dev, entries, base, kind, sample_rows)
            x = [train_features[c.spec.table_name][k] for c in train for k in sorted(c.labels)]
            y = [c.labels[k] for c in train for k in sorted(c.labels)]
            estimator = LogisticRegression(C=1., solver="lbfgs", max_iter=1000, random_state=seed)
            with threadpool_limits(limits=1), warnings.catch_warnings():
                warnings.simplefilter("error", ConvergenceWarning)
                estimator.fit(x, y, sample_weight=compute_sample_weight("balanced", y))
                coefficients, intercept = estimator.coef_[0].tolist(), float(estimator.intercept_[0])
                parity_x = x + [v for pairs in dev_features.values() for v in pairs.values()]
                error = float(np.max(np.abs(estimator.predict_proba(parity_x)[:, 1] -
                    np.array([linear_score(coefficients, intercept, v) for v in parity_x]))))
            if error > 1e-9:
                raise ValueError("Portable measurement classifier differs from fitted predictions")
            scores = {name: {k: linear_score(coefficients, intercept, v) for k, v in pairs.items()} for name, pairs in dev_features.items()}
            trials, best = [], None
            for i in range(21):
                threshold = i / 20
                rows, metrics = measurements(dev, scores, threshold, kind)
                key = metrics["f1"]["value"] or 0., metrics["precision"]["value"] or 0., threshold
                trials.append({"threshold": threshold, "metrics": metrics})
                if best is None or key > best[0]: best = key, threshold, rows, metrics
            definition = MeasurementDefinition(kind=kind, features=feature_names(kind), feature_sha256=feature_hash(), base_model=base,
                base_file_sha256=base_file_sha, archive_sha256=manifest.archive.sha256, manifest_sha256=manifest_sha,
                coefficients=coefficients, intercept=intercept, threshold=best[1], sample_rows=sample_rows, seed=seed,
                sklearn_version=sklearn.__version__, train=base.definition.train, development=base.definition.development,
                protocol="wdc-measurement-ablation-v1")
            model = MeasurementModel(format="docify.measurement-pair-matcher", format_version=1,
                definition=definition, sha256=digest(definition.model_dump()))
            encoded = json.dumps(model.model_dump(), ensure_ascii=False, allow_nan=False, indent=2) + "\n"
            if len(encoded.encode()) > MAX_MODEL_BYTES: raise ValueError("Measurement model exceeds 2 MiB")
            report = {"kind": kind, "model_sha256": model.sha256, "threshold": best[1], "features": definition.features,
                "coefficients": dict(zip(definition.features, coefficients)), "intercept": intercept,
                "training_pairs": len(y), "development_metrics": best[3], "threshold_trials": trials,
                "portable_probability_max_abs_error": error, "fit_and_feature_seconds": time.perf_counter() - before,
                "design_sha256": digest(plan)}
            publish(output / kind, {"model.json": encoded, "training-report.json": report,
                "development-pairs.jsonl": "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in best[2])})
            reports[kind] = report
        _, baseline_metrics = measurements(dev, text_scores(dev, entries, base.definition), base.definition.threshold, "tfidf")
        summary = {"format": "docify.measurement-training", "format_version": 1, "design_sha256": digest(plan),
            "train": corpus_summary(train), "development": corpus_summary(dev), "frozen_tfidf_development": baseline_metrics,
            "models": reports, "total_seconds": time.perf_counter() - started,
            "environment": {"scikit_learn": sklearn.__version__, "numpy": np.__version__},
            "notes": [plan["scope"], plan["selection"], plan["vocabulary"],
                "Features are learned signals, not automatic match rejection, unit conversion or approved import decisions.",
                "The base model and all existing model artifacts are unchanged. The lexical control uses the same new sampling and fitting procedure without measurement features."]}
        if (load_wdc(manifest_path)[1] != manifest_sha or file_sha(base_model_path) != base_file_sha or
                any(file_sha(Path(__file__).with_name(n)) != sha for n, sha in implementation.items())):
            raise ValueError("Frozen inputs or implementation changed during fitting")
        write_json(output / "summary.json", summary)
        write_json(output / "run-state.json", {"status": "complete", "design_sha256": digest(plan), "summary_sha256": file_sha(output / "summary.json")})
        return summary
    except BaseException as error:
        write_json(output / "run-state.json", {"status": "failed", "design_sha256": digest(plan), "error_type": type(error).__name__, "message": str(error)})
        raise
