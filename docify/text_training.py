"""Train lexical TF-IDF pair matchers on train columns and explicit pair labels."""
from __future__ import annotations

from collections import Counter
import hashlib
import json
from pathlib import Path
import platform
import time
import warnings

from . import __version__
from .evaluation import peak_rss
from .matching_model import MAX_MODEL_BYTES, digest
from .text_matching import (MAX_SAMPLES, MAX_TERMS, MAX_VALUE_CHARS, TEXT_KINDS, PortableTfidf,
    TextDefinition, TextModel, TfidfState, case_documents, check_text_budget, feature_matrices, feature_names,
    fit_documents, linear_score, text_feature_hash)
from .training import publish
from .wdc_data import collect_pairs, identity, load_wdc, overlaps
from .wdc_experiments import code_hashes, corpus_summary, measurements


def export_vectorizer(estimator, analyzer):
    return TfidfState(analyzer=analyzer, terms=estimator.get_feature_names_out().tolist(), idf=estimator.idf_.tolist())


def select_vocabulary(corpus, analyze, limit=MAX_TERMS):
    """Resolve feature-frequency ties explicitly before any NumPy feature pruning."""
    if type(limit) is not int or not 1 <= limit <= MAX_TERMS:
        raise ValueError("Invalid vocabulary limit")
    frequencies = Counter()
    for document in corpus:
        frequencies.update(analyze(document))
    if not frequencies:
        raise ValueError("Text training corpus has an empty vocabulary")
    ranked = sorted(frequencies, key=lambda term: (-frequencies[term], term))
    selected = sorted(ranked[:limit])
    cutoff = frequencies[ranked[min(limit, len(ranked)) - 1]]
    above = sum(value > cutoff for value in frequencies.values())
    tied = sum(value == cutoff for value in frequencies.values())
    return {term: index for index, term in enumerate(selected)}, {
        "policy": "raw term frequency descending; Unicode lexicographic order for ties; selected indices lexicographic",
        "limit": limit, "distinct_terms": len(frequencies), "selected_terms": len(selected),
        "cutoff_frequency": cutoff, "terms_above_cutoff": above, "terms_tied_at_cutoff": tied,
        "selected_at_cutoff": len(selected) - above, "selected_terms_sha256": digest(selected)}


def train_text_wdc(manifest_path, *, kind, output, seed=42):
    if kind not in TEXT_KINDS or type(seed) is not int or not 0 <= seed <= 2**32 - 1:
        raise ValueError("Invalid text model kind or seed")
    if output.exists():
        raise ValueError("Choose a new output directory; existing experiments are never overwritten")
    started = time.perf_counter()
    manifest, manifest_sha, entries = load_wdc(manifest_path)
    train, development = [collect_pairs(manifest, entries, split) for split in ("train", "development")]
    if (len({c.spec.source.sha256 for c in train}) < 2
            or overlaps([c.spec for c in development], [identity(c.spec) for c in train])):
        raise ValueError("Text training needs distinct sources and disjoint development table bytes")
    if any({v for c in cases for v in c.labels.values()} != {0, 1} for cases in (train, development)):
        raise ValueError("Train/development need explicit positive and negative pair labels")
    documents = case_documents(train, entries, kind)
    development_documents = case_documents(development, entries, kind)
    corpus = fit_documents(documents, kind)
    check_text_budget(corpus + fit_documents(development_documents, kind))
    try:
        import numpy as np
        import sklearn
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.linear_model import LogisticRegression
        from sklearn.exceptions import ConvergenceWarning
        from sklearn.utils.class_weight import compute_sample_weight
        from threadpoolctl import threadpool_limits
    except ImportError as error:
        raise ValueError("Training needs: python3 -m pip install -e '.[dev,models]'") from error
    before = time.perf_counter()
    common = dict(lowercase=False, norm="l2", sublinear_tf=True, smooth_idf=True)
    word = TfidfVectorizer(analyzer="word", ngram_range=(1, 2), token_pattern=r"(?u)\b\w+\b", **common)
    character = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), **common)
    word_vocabulary, word_selection = select_vocabulary(corpus, word.build_analyzer())
    char_vocabulary, char_selection = select_vocabulary(corpus, character.build_analyzer())
    word.set_params(vocabulary=word_vocabulary)
    character.set_params(vocabulary=char_vocabulary)
    word.fit(corpus); character.fit(corpus)
    word_state, char_state = export_vectorizer(word, "word"), export_vectorizer(character, "char_wb")
    portable_word, portable_char = PortableTfidf(word_state), PortableTfidf(char_state)
    all_texts = sorted({"", *corpus, *fit_documents(development_documents, kind)})
    def reference_transform(estimator):
        matrix = estimator.transform(all_texts)
        # Keep the independently transformed sklearn reference sparse, including its normalization.
        lookup = {text: dict(zip(matrix.getrow(i).indices.tolist(), matrix.getrow(i).data.tolist())) for i, text in enumerate(all_texts)}
        return lookup.__getitem__
    reference_word, reference_char = reference_transform(word), reference_transform(character)
    vector_error = 0.
    for text in all_texts:
        for reference, portable in ((reference_word(text), portable_word.transform(text)), (reference_char(text), portable_char.transform(text))):
            vector_error = max(vector_error, max((abs(reference.get(i, 0.) - portable.get(i, 0.)) for i in reference.keys() | portable.keys()), default=0.))
    if vector_error > 1e-9:
        raise ValueError("Portable TF-IDF differs from fitted vectorizers")
    train_features = feature_matrices(train, documents, kind, reference_word, reference_char)
    dev_features = feature_matrices(development, development_documents, kind, reference_word, reference_char)
    portable_train = feature_matrices(train, documents, kind, portable_word.transform, portable_char.transform)
    portable_dev = feature_matrices(development, development_documents, kind, portable_word.transform, portable_char.transform)
    feature_error = max(abs(a - b) for reference, portable in ((train_features, portable_train), (dev_features, portable_dev))
        for name, pairs in reference.items() for key, values in pairs.items() for a, b in zip(values, portable[name][key]))
    if feature_error > 1e-9:
        raise ValueError("Portable text pair features differ from fitted vectorizers")
    x = [train_features[c.spec.table_name][key] for c in train for key in sorted(c.labels)]
    y = [c.labels[key] for c in train for key in sorted(c.labels)]
    estimator = LogisticRegression(C=1., solver="lbfgs", max_iter=1000, random_state=seed)
    with threadpool_limits(limits=1), warnings.catch_warnings():
        warnings.simplefilter("error", ConvergenceWarning)
        try:
            estimator.fit(x, y, sample_weight=compute_sample_weight("balanced", y))
        except ConvergenceWarning as error:
            raise ValueError("Text classifier did not converge") from error
        coefficients, intercept = estimator.coef_[0].tolist(), float(estimator.intercept_[0])
        parity_x = x + [values for pairs in dev_features.values() for values in pairs.values()]
        portable_x = [portable_train[c.spec.table_name][key] for c in train for key in sorted(c.labels)] + [values for pairs in portable_dev.values() for values in pairs.values()]
        probability_error = float(np.max(np.abs(estimator.predict_proba(parity_x)[:, 1] - np.array([linear_score(coefficients, intercept, values) for values in portable_x]))))
    if probability_error > 1e-9:
        raise ValueError("Portable text classifier differs from fitted predictions")
    fit_seconds = time.perf_counter() - before
    dev_scores = {name: {key: linear_score(coefficients, intercept, values) for key, values in pairs.items()} for name, pairs in dev_features.items()}
    best, trials = None, []
    for index in range(21):
        threshold = index / 20
        rows, values = measurements(development, dev_scores, threshold, kind)
        key = values["f1"]["value"] or 0., values["precision"]["value"] or 0., threshold
        trials.append({"threshold": threshold, "precision": values["precision"], "recall": values["recall"], "f1": values["f1"]})
        if best is None or key > best[0]:
            best = key, threshold, rows, values
    definition = TextDefinition(kind=kind, features=feature_names(kind), feature_sha256=text_feature_hash(),
        archive_sha256=manifest.archive.sha256, manifest_sha256=manifest_sha, word=word_state, character=char_state,
        coefficients=coefficients, intercept=intercept, threshold=best[1], seed=seed, sklearn_version=sklearn.__version__,
        train=[identity(c.spec) for c in train], development=[identity(c.spec) for c in development], protocol="wdc-labeled-pairs-v1")
    model = TextModel(format="docify.text-pair-matcher", format_version=1, definition=definition, sha256=digest(definition.model_dump()))
    encoded = json.dumps(model.model_dump(), ensure_ascii=False, allow_nan=False, indent=2) + "\n"
    if len(encoded.encode()) > MAX_MODEL_BYTES:
        raise ValueError("Text model exceeds 2 MiB")
    if load_wdc(manifest_path)[1] != manifest_sha:
        raise ValueError("WDC inputs changed during text training")
    report = {"format": "docify.text-training", "docify_version": __version__, "model": kind,
        "model_sha256": model.sha256, "archive_sha256": manifest.archive.sha256, "manifest_sha256": manifest_sha,
        "train": corpus_summary(train), "development": corpus_summary(development), "training_pairs": len(y),
        "vocabulary_fit_documents": len(corpus), "vocabulary_terms": {"word": len(word_state.terms), "character": len(char_state.terms)},
        "vocabulary_selection": {"word": word_selection, "character": char_selection},
        "features": definition.features, "coefficients": dict(zip(definition.features, coefficients)), "intercept": intercept,
        "parameters": {"C": 1., "solver": "lbfgs", "max_iter": 1000, "class_weight": "balanced via sample_weight",
            "max_features_per_vectorizer": MAX_TERMS, "word_ngrams": [1, 2], "character_ngrams": [3, 5],
            "character_analyzer": "char_wb", "sublinear_tf": True, "smooth_idf": True, "norm": "l2",
            "value_samples_per_column": 0 if kind == "tfidf-headers" else MAX_SAMPLES, "value_char_limit": MAX_VALUE_CHARS},
        "seed": seed, "threshold": best[1], "selection": "Maximize development labeled-pair F1, then precision, then threshold, grid step 0.05",
        "development_metrics": best[3], "threshold_trials": trials,
        "portable_vector_max_abs_error": vector_error, "portable_feature_max_abs_error": feature_error,
        "portable_probability_max_abs_error": probability_error,
        "fit_seconds": fit_seconds, "total_seconds": time.perf_counter() - started, "peak_process_rss_bytes": peak_rss(),
        "environment": {"python": platform.python_version(), "scikit_learn": sklearn.__version__, "numpy": np.__version__},
        "implementation_sha256": {**code_hashes(), **{name: hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest() for name in ("text_matching.py", "text_training.py")}},
        "notes": ["Vocabulary and IDF fitted on train columns only; classifier fitted on explicit train labels only. Development selects threshold; test labels never parsed.",
            "Unknown pairs are not negative examples. Train columns without pair labels may contribute unsupervised vocabulary only.",
            "Classical lexical NLP: no pretrained transformer, semantic embeddings or external service. Combined model concatenates four rule and six text features.",
            "Sampling is first bounded unique normalized nonempty values in input order. TF-IDF cannot resolve synonyms without lexical/instance evidence.",
            "All proposals unconfirmed; no MongoDB writes, row-conversion truth or production matcher changes.",
            "Exported vocabulary can retain sensitive input tokens. Keep artifacts local; diagnostics omit raw values and vocabulary."]}
    publish(output, {"model.json": encoded, "training-report.json": report,
        "development-pairs.jsonl": "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in best[2]),
        "report.md": f"# WDC text matcher\n\nModel: {kind}. Train labels: {len(y)}. Development threshold: {best[1]}.\n\nLexical TF-IDF, train-only vocabulary/IDF, explicit pair labels. See training-report.json for parity, bounds and limitations. Model vocabulary may contain sensitive tokens.\n"})
    return report
