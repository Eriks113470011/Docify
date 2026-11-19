import builtins
from copy import deepcopy
import json
import math
from pathlib import Path
import subprocess
import sys
import tracemalloc

import pytest

from docify.matching_model import digest, load_model
from docify.text_matching import (MAX_SAMPLES, MAX_TEXT, PortableTfidf, TfidfState, case_documents,
    column_documents, cosine, feature_names, fit_documents, linear_score, load_text_model, normalize_text,
    terms, text_scores)
from docify.text_training import select_vocabulary, train_text_wdc
from docify.wdc_data import collect_pairs, load_wdc, prepare_wdc
from docify.wdc_experiments import evaluate_wdc, load_pair_model, train_wdc
from wdc_support import alter_labels, members, table, write_zip


@pytest.fixture(scope="module")
def fitted_text(tmp_path_factory):
    pytest.importorskip("sklearn")
    root = tmp_path_factory.mktemp("text-models")
    archive = write_zip(root / "input.zip"); corpus = root / "corpus"
    prepare_wdc(archive, output=corpus)
    path = corpus / "manifest.json"
    models, reports = {}, {}
    for kind in ("tfidf", "tfidf-rules", "tfidf-headers"):
        target = root / kind
        reports[kind] = train_text_wdc(path, kind=kind, output=target)
        models[kind] = target / "model.json"
    for kind in ("logistic", "gradient-boosting"):
        target = root / kind
        train_wdc(path, kind=kind, output=target)
        models[kind] = target / "model.json"
    return path, models, reports


def test_normalization_sampling_and_column_position():
    assert normalize_text("customerID / HTTPServer_Name HÔPITAL") == "customer id http server name hôpital"
    rows = [["  repeated  ", "X"]] * 2 + [[str(i), "Y"] for i in range(100)]
    raw = table(["Name", "Name"], rows)
    docs = column_documents(raw, include_values=True)
    assert docs[0][0] == docs[1][0] == "name"
    assert docs[0][1].split()[0] == "repeated"
    assert len(docs[0][1].split()) == MAX_SAMPLES
    assert docs[1][1] == "x y"
    assert all(values == "" for _, values in column_documents(raw, include_values=False))
    long = column_documents(table(["A" * 2000], [["B" * 10000]]), include_values=True)
    assert len(long[0][0]) <= MAX_TEXT and len(long[0][1]) == 160


def test_vocabulary_cutoff_resolves_ties_by_term_independent_of_document_order():
    documents = ["zeta beta", "alpha beta", "delta gamma"]
    expected = {"alpha": 0, "beta": 1, "delta": 2}
    vocabulary, report = select_vocabulary(documents, str.split, limit=3)
    reordered, second = select_vocabulary(list(reversed(documents)), str.split, limit=3)
    assert vocabulary == reordered == expected
    assert report == second
    assert report["cutoff_frequency"] == 1
    assert report["terms_above_cutoff"] == 1
    assert report["terms_tied_at_cutoff"] == 4
    assert report["selected_at_cutoff"] == 2


def test_vocabulary_selection_uses_raw_frequency_and_keeps_all_terms_when_uncapped():
    vocabulary, report = select_vocabulary(["z z z a b", "a c"], str.split, limit=2)
    assert vocabulary == {"a": 0, "z": 1}
    assert report["selected_terms_sha256"] == digest(["a", "z"])
    assert select_vocabulary(["z a a"], str.split, limit=10)[0] == {"a": 0, "z": 1}
    with pytest.raises(ValueError, match="empty vocabulary"):
        select_vocabulary([""], str.split)


@pytest.mark.parametrize("limit", [0, -1, True, 4097])
def test_vocabulary_selection_rejects_invalid_limits(limit):
    with pytest.raises(ValueError): select_vocabulary(["text"], str.split, limit=limit)


def test_text_training_bypasses_library_frequency_pruning(fitted_text, tmp_path, monkeypatch):
    from sklearn.feature_extraction.text import TfidfVectorizer
    original = TfidfVectorizer.fit
    def checked(self, raw_documents, y=None):
        assert self.max_features is None
        assert self.vocabulary is not None
        assert list(self.vocabulary) == sorted(self.vocabulary)
        assert sorted(self.vocabulary.values()) == list(range(len(self.vocabulary)))
        return original(self, raw_documents, y)
    monkeypatch.setattr(TfidfVectorizer, "fit", checked)
    report = train_text_wdc(fitted_text[0], kind="tfidf", output=tmp_path / "fit")
    assert report["vocabulary_selection"]["word"]["selected_terms"] == report["vocabulary_terms"]["word"]


def test_portable_tfidf_known_weights_zero_vectors_and_cosine():
    state = TfidfState(analyzer="word", terms=["cat", "dog"], idf=[1., 2.])
    encoder = PortableTfidf(state)
    weights = encoder.transform("cat cat dog")
    expected = [1 + math.log(2), 2.]
    norm = math.sqrt(sum(v*v for v in expected))
    assert weights == pytest.approx({0: expected[0] / norm, 1: expected[1] / norm})
    assert encoder.transform("unknown") == encoder.transform("") == {}
    assert cosine(weights, weights) == pytest.approx(1.)
    assert cosine({}, weights) == 0.
    with pytest.raises(ValueError): encoder.transform("x" * (MAX_TEXT + 1))
    assert terms("a", "char_wb") == [" a "]


@pytest.mark.parametrize("limit", ["documents", "characters"])
def test_text_corpus_budgets(limit, monkeypatch):
    import docify.text_matching as text
    monkeypatch.setattr(text, "MAX_DOCUMENTS" if limit == "documents" else "MAX_CORPUS_CHARS", 1)
    with pytest.raises(ValueError, match="Text corpus exceeds"):
        fit_documents({"case": ([('source', 'value')], [('target', 'value')])}, "tfidf")


@pytest.mark.parametrize("analyzer", ["word", "char_wb"])
def test_tokenization_against_installed_sklearn(analyzer):
    pytest.importorskip("sklearn")
    from sklearn.feature_extraction.text import TfidfVectorizer
    ngrams = (1, 2) if analyzer == "word" else (3, 5)
    vectorizer = TfidfVectorizer(analyzer=analyzer, ngram_range=ngrams, lowercase=False, token_pattern=r"(?u)\b\w+\b")
    analyze = vectorizer.build_analyzer()
    for text in ["", "a", "id", "a b", "first last name", "hôpital 東京 café", "a  b\nc", "price 10 50"]:
        assert terms(text, analyzer) == analyze(text)


@pytest.mark.parametrize("change", ["duplicate", "shape", "nan", "negative", "long", "empty"])
def test_invalid_vocabulary_state(change):
    values = dict(analyzer="word", terms=["cat", "dog"], idf=[1., 2.])
    if change == "duplicate": values["terms"] = ["cat", "cat"]
    elif change == "shape": values["idf"] = [1.]
    elif change == "nan": values["idf"][0] = float("nan")
    elif change == "negative": values["idf"][0] = -1.
    elif change == "long": values["terms"][0] = "x" * (MAX_TEXT + 1)
    else: values["terms"][0] = ""
    with pytest.raises(ValueError): TfidfState.model_validate(values)


@pytest.mark.parametrize("values", [[True, 0.], [float("nan"), 0.], [1.1, 0.], [0.], [-1., 0.]])
def test_bad_classifier_feature_vectors(values):
    with pytest.raises(ValueError): linear_score([1., 2.], 0., values)


@pytest.mark.parametrize("kind, dimension", [("tfidf", 6), ("tfidf-rules", 10), ("tfidf-headers", 2)])
def test_fit_export_and_portable_predictions(fitted_text, kind, dimension, tmp_path):
    path, models, reports = fitted_text
    report = reports[kind]
    model = load_text_model(models[kind])
    assert len(model.definition.features) == len(model.definition.coefficients) == dimension
    assert model.definition.features == feature_names(kind)
    assert report["training_pairs"] == 8
    assert report["portable_vector_max_abs_error"] < 1e-9
    assert report["portable_feature_max_abs_error"] < 1e-9
    assert report["portable_probability_max_abs_error"] < 1e-9
    assert len(report["threshold_trials"]) == 21
    manifest, _, entries = load_wdc(path)
    cases = collect_pairs(manifest, entries, "development")
    scores = text_scores(cases, entries, model.definition)
    rows = [json.loads(line) for line in (models[kind].parent / "development-pairs.jsonl").read_text().splitlines()]
    for row in rows:
        assert scores[row["table_pair"]][row["source_index"], row["target_index"]] == pytest.approx(row["score"], abs=1e-9)
    with pytest.raises(ValueError): load_pair_model(models[kind])
    with pytest.raises(ValueError): load_model(models[kind])
    with pytest.raises(ValueError, match="never overwritten"):
        train_text_wdc(path, kind=kind, output=models[kind].parent)


@pytest.mark.parametrize("mutation", ["checksum", "features", "dimensions", "provenance", "analyzers", "implementation", "version", "extra"])
def test_text_model_validation(fitted_text, tmp_path, mutation):
    raw = json.loads(fitted_text[1]["tfidf"].read_text())
    definition = raw["definition"]
    if mutation == "checksum": definition["threshold"] = .123
    elif mutation == "features": definition["features"].reverse()
    elif mutation == "dimensions": definition["coefficients"].pop()
    elif mutation == "provenance": definition["development"] = deepcopy(definition["train"])
    elif mutation == "analyzers": definition["word"]["analyzer"] = "char_wb"
    elif mutation == "implementation": definition["feature_sha256"] = "0" * 64
    elif mutation == "version": raw["format_version"] = True
    else: raw["execute"] = "arbitrary.module"
    if mutation != "checksum": raw["sha256"] = digest(definition)
    path = tmp_path / "bad.json"; path.write_text(json.dumps(raw))
    with pytest.raises(ValueError): load_text_model(path)


def test_text_model_rejects_non_json_and_oversized_input(tmp_path):
    path = tmp_path / "bad.json"
    for content in [b'\x80\x04pickle', b'{"format":1,"format":2}', b'x' * (2 * 1024 * 1024 + 1)]:
        path.write_bytes(content)
        with pytest.raises(ValueError): load_text_model(path)


def test_train_vocabulary_coefficients_ignore_development_and_test_text(fitted_text, tmp_path, monkeypatch):
    import docify.text_training as training
    entries = members()
    entries["test/test_correspondences.csv"] = b"test labels must not be parsed"
    entries["valid/webtables/gamma.csv"] = table(["record_id", "amount", "note"], [["developmentuniquetoken", "999", "developmentsecret"]])
    archive = write_zip(tmp_path / "input.zip", entries); directory = tmp_path / "corpus"
    prepare_wdc(archive, output=directory)
    seen = []
    original = training.collect_pairs
    def collect(manifest, values, split):
        seen.append(split)
        return original(manifest, values, split)
    monkeypatch.setattr(training, "collect_pairs", collect)
    import pymongo
    monkeypatch.setattr(pymongo, "MongoClient", lambda *a, **kw: pytest.fail("Training tried MongoDB"))
    target = tmp_path / "fit"
    train_text_wdc(directory / "manifest.json", kind="tfidf", output=target)
    new = load_text_model(target / "model.json").definition
    old = load_text_model(fitted_text[1]["tfidf"]).definition
    assert seen == ["train", "development"]
    assert new.word == old.word and new.character == old.character
    assert new.coefficients == old.coefficients and new.intercept == old.intercept
    assert "developmentuniquetoken" not in new.word.terms and "developmentsecret" not in new.word.terms
    assert new.archive_sha256 != old.archive_sha256


def test_header_only_ablation_does_not_learn_instance_tokens(fitted_text):
    definition = load_text_model(fitted_text[1]["tfidf-headers"]).definition
    assert "private" not in definition.word.terms and "alpha" not in definition.word.terms
    rich = load_text_model(fitted_text[1]["tfidf"]).definition
    assert "private" in rich.word.terms and "alpha" in rich.word.terms


def test_mixed_model_evaluation_without_ml_imports(fitted_text, tmp_path, monkeypatch):
    import pymongo
    monkeypatch.setattr(pymongo, "MongoClient", lambda *a, **kw: pytest.fail("Evaluation tried MongoDB"))
    original = builtins.__import__
    def guarded(name, *args, **kwargs):
        if name.split(".")[0] in {"sklearn", "numpy", "pickle", "joblib"}: pytest.fail(f"Runtime imported {name}")
        return original(name, *args, **kwargs)
    monkeypatch.setattr(builtins, "__import__", guarded)
    report = evaluate_wdc(fitted_text[0], model_paths=list(fitted_text[1].values()), split="test", overlap_policy="exclude", output=tmp_path / "out", measure_memory=True)
    assert len(report["methods"]) == 9
    assert report["evaluated"]["table_pairs"] == 1 and len(report["excluded_pairs"]) == 1
    assert all(m["labeled_pairs"] == 4 and m["unknown_pairs"] == 2 for m in report["methods"].values())
    assert all(v > 0 for v in report["python_scoring_peak_allocated_bytes"].values())
    assert len(report["python_scoring_peak_allocated_bytes"]) == 9
    assert all(v > 0 for v in report["model_artifact_bytes"].values())
    assert not tracemalloc.is_tracing()
    text = (tmp_path / "out" / "pair-results.jsonl").read_text()
    assert "private business value" not in text
    assert all(not json.loads(line)["confirmed"] for line in text.splitlines())


def test_overlap_guard_before_text_test_labels(fitted_text, tmp_path, monkeypatch):
    import docify.wdc_experiments as evaluation
    monkeypatch.setattr(evaluation, "collect_pairs", lambda *a: pytest.fail("Read test before overlap decision"))
    with pytest.raises(ValueError, match="overlap"):
        evaluate_wdc(fitted_text[0], model_paths=[fitted_text[1]["tfidf"]], split="test", output=tmp_path / "blocked")


def test_existing_allocation_trace_preserved(fitted_text, tmp_path):
    tracemalloc.start()
    try:
        report = evaluate_wdc(fitted_text[0], model_paths=[fitted_text[1]["tfidf"]], split="development", output=tmp_path / "trace", measure_memory=True)
        assert tracemalloc.is_tracing()
        assert report["memory_measurement_unavailable_existing_trace"] is True
        assert report["python_scoring_peak_allocated_bytes"] == {}
    finally:
        tracemalloc.stop()


def test_changed_corpus_prevents_text_training_publication(fitted_text, tmp_path, monkeypatch):
    import docify.text_training as training
    archive = write_zip(tmp_path / "input.zip"); directory = tmp_path / "corpus"
    prepare_wdc(archive, output=directory)
    original = training.measurements
    def changed(*args, **kwargs):
        result = original(*args, **kwargs)
        (directory / "archive.zip").write_bytes(b"changed")
        return result
    monkeypatch.setattr(training, "measurements", changed)
    with pytest.raises(ValueError, match="SHA-256"):
        train_text_wdc(directory / "manifest.json", kind="tfidf", output=tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_text_cli_fit_and_evaluate(tmp_path):
    pytest.importorskip("sklearn")
    def cli(*args):
        return subprocess.run([sys.executable, "-m", "docify.cli", *map(str, args)], capture_output=True, text=True)
    archive = write_zip(tmp_path / "input.zip"); directory = tmp_path / "corpus"
    prepare_wdc(archive, output=directory)
    target = tmp_path / "model"
    result = cli("train-text-wdc", "--manifest", directory / "manifest.json", "--model", "tfidf-rules", "--output", target)
    assert result.returncode == 0, result.stderr
    output = json.loads(result.stdout)
    assert set(output["vocabulary_sha256"]) == {"word", "character"}
    assert all(len(value) == 64 for value in output["vocabulary_sha256"].values())
    result = cli("evaluate-wdc", "--manifest", directory / "manifest.json", "--model", target / "model.json", "--split", "test", "--overlap-policy", "exclude", "--measure-memory", "--output", tmp_path / "out")
    assert result.returncode == 0, result.stderr
    assert "| tfidf-rules |" in result.stdout
