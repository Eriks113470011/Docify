import hashlib
import io
import json
import math
import os
from copy import deepcopy
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest

from docify.matching_model import digest
from docify.semantic_encoder import (DIMENSIONS, FILES, MAX_TOKENS, MiniLMEncoder, checked_bytes,
    encoder_identity, prepare_encoder, verify_encoder)
from docify.semantic_matching import (case_documents, classifier_scores, column_documents, cosine,
    feature_names, load_semantic_model, readable, semantic_scores)
from docify.semantic_training import train_semantic_wdc
from docify.wdc_data import collect_pairs, load_wdc, prepare_wdc
from docify.wdc_experiments import evaluate_wdc, load_benchmark_model
from wdc_support import alter_labels, members, table, write_zip


class FakeEncoder:
    """Deterministic local test double for split/export logic, never benchmark results."""
    def __init__(self, directory):
        self.details = {"test_double": True}

    def encode(self, texts):
        def vector(text):
            raw = hashlib.sha256(text.encode()).digest()
            values = [float(v - 128) for v in raw] + [0.] * (DIMENSIONS - len(raw))
            norm = math.sqrt(sum(v * v for v in values))
            return tuple(v / norm for v in values) if text else (0.,) * DIMENSIONS
        return {text: vector(text) for text in set(texts) | {""}}


@pytest.fixture
def fake_backend(monkeypatch):
    import docify.semantic_encoder as encoder
    import docify.semantic_matching as matching
    import docify.semantic_training as training
    monkeypatch.setattr(matching, "MiniLMEncoder", FakeEncoder)
    monkeypatch.setattr(training, "MiniLMEncoder", FakeEncoder)
    monkeypatch.setattr(encoder, "verify_encoder", lambda path: encoder_identity())
    monkeypatch.setattr(training, "verify_encoder", lambda path: encoder_identity())


@pytest.fixture(scope="module")
def fitted_semantic(tmp_path_factory):
    pytest.importorskip("sklearn")
    root = tmp_path_factory.mktemp("semantic-heads")
    corpus = root / "corpus"
    prepare_wdc(write_zip(root / "input.zip"), output=corpus)
    models, reports = {}, {}
    import docify.semantic_training as training
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(training, "MiniLMEncoder", FakeEncoder)
        patch.setattr(training, "verify_encoder", lambda path: encoder_identity())
        for kind in ("semantic", "semantic-rules"):
            output = root / kind
            reports[kind] = train_semantic_wdc(corpus / "manifest.json", kind=kind, encoder_path=root, output=output)
            models[kind] = output / "model.json"
    return corpus / "manifest.json", models, reports


def test_readable_bounded_samples_and_duplicate_header_positions():
    assert readable("HTTPServer_Name customerID HÔPITAL") == "HTTP Server Name customer ID HÔPITAL"
    rows = [["  repeat ", "10.50"]] * 2 + [[str(i), "X"] for i in range(50)]
    docs = column_documents(table(["Name", "Name"], rows))
    assert docs[0][0] == docs[1][0] == "Name"
    assert docs[0][1].split("; ") == ["repeat", *map(str, range(19))]
    assert docs[1][1] == "10.50; X"
    assert docs[0][2].startswith("Column: Name. Values: repeat")
    long = column_documents(table(["A" * 1000], [["B" * 1000]]))
    assert len(long[0][0]) == 512 and len(long[0][1]) == 160 and len(long[0][2]) <= 4096
    assert column_documents(table([""], [[""]]))[0] == ("", "", "")


@pytest.mark.parametrize("limit", ["MAX_DOCUMENTS", "MAX_CHARS"])
def test_text_budget_before_encoder(fitted_semantic, monkeypatch, limit):
    import docify.semantic_matching as matching
    manifest, _, entries = load_wdc(fitted_semantic[0])
    cases = collect_pairs(manifest, entries, "development")
    monkeypatch.setattr(matching, limit, 1)
    with pytest.raises(ValueError, match="budget"):
        case_documents(cases, entries)


def test_cosine_negative_zero_and_sigmoid():
    unit = (1.,) + (0.,) * 383
    assert cosine(unit, unit) == 1.
    assert cosine(unit, tuple(-v for v in unit)) == -1.
    assert cosine(unit, (0.,) * 384) == 0.
    with pytest.raises(ValueError): cosine([1.], [1.])
    with pytest.raises(ValueError): cosine((float("nan"),) + unit[1:], unit)
    for intercept, expected in [(1e6, 1.), (-1e6, 0.)]:
        assert classifier_scores({"a": {(0, 0): [-1.]}}, [1.], intercept)["a"][0, 0] == expected
    with pytest.raises(ValueError): classifier_scores({"a": {(0, 0): [2.]}}, [1.], 0.)


@pytest.mark.parametrize("mutation", ["checksum", "features", "dimension", "nan", "intercept", "implementation",
    "encoder", "version", "extra", "provenance"])
def test_strict_classifier_loading(fitted_semantic, tmp_path, mutation):
    raw = json.loads(fitted_semantic[1]["semantic"].read_text())
    d = raw["definition"]
    if mutation == "checksum": d["threshold"] = .123
    elif mutation == "features": d["features"].reverse()
    elif mutation == "dimension": d["coefficients"].pop()
    elif mutation == "nan": d["coefficients"][0] = float("nan")
    elif mutation == "intercept": d["intercept"] = 1e7
    elif mutation == "implementation": d["feature_sha256"] = "0" * 64
    elif mutation == "encoder": d["encoder"]["revision"] = "main"
    elif mutation == "version": raw["format_version"] = True
    elif mutation == "extra": d["pickle"] = "unused"
    elif mutation == "provenance": d["development"][0] = deepcopy(d["train"][0])
    if mutation not in {"checksum", "nan"}: raw["sha256"] = digest(d)
    path = tmp_path / "bad.json"; path.write_text(json.dumps(raw))
    with pytest.raises(ValueError): load_semantic_model(path)


def test_invalid_json_and_size(tmp_path):
    path = tmp_path / "bad.json"
    for text in ['{"format":1,"format":2}', '[]', 'not json', 'x' * (2 * 1024 * 1024 + 1)]:
        path.write_text(text)
        with pytest.raises(ValueError): load_benchmark_model(path)


def test_fit_parity_features_and_no_values_in_export(fitted_semantic):
    for kind, path in fitted_semantic[1].items():
        model = load_benchmark_model(path)
        assert model.definition.features == feature_names(kind)
        report = fitted_semantic[2][kind]
        assert report["portable_probability_max_abs_error"] < 1e-9
        assert report["train"]["labeled_pairs"] == 8
        assert report["development"]["labeled_pairs"] == 4
        assert report["parameters"]["encoder_frozen"] is True
        assert "private business value" not in path.read_text()
        assert "embeddings" not in json.loads(path.read_text())["definition"]


def test_no_test_parsing_and_dev_does_not_fit_head(fitted_semantic, fake_backend, tmp_path, monkeypatch):
    import docify.semantic_training as training
    original_collect = training.collect_pairs
    seen = []
    def collect(manifest, data, split):
        assert split != "test"
        seen.append(split)
        return original_collect(manifest, data, split)
    monkeypatch.setattr(training, "collect_pairs", collect)
    # Keep valid ground-truth headers aligned with changed raw headers.
    entries = members()
    entries["valid/webtables/gamma.csv"] = table(["record_id", "amount", "note"], [["new", "987", "dev-only"]])
    entries["test/test_correspondences.csv"] = b"broken test annotations\n"
    corpus = tmp_path / "aligned"
    prepare_wdc(write_zip(tmp_path / "aligned.zip", entries), output=corpus)
    train_semantic_wdc(corpus / "manifest.json", kind="semantic", encoder_path=tmp_path, output=tmp_path / "head")
    new = load_semantic_model(tmp_path / "head/model.json").definition
    old = load_semantic_model(fitted_semantic[1]["semantic"]).definition
    assert new.coefficients == old.coefficients and new.intercept == old.intercept
    assert seen == ["train", "development"]


@pytest.mark.parametrize("changed", ["corpus", "model", "encoder"])
def test_changed_inputs_prevent_publication(fitted_semantic, fake_backend, tmp_path, monkeypatch, changed):
    import docify.semantic_training as training
    import docify.wdc_experiments as experiments
    original = experiments.measurements
    models = []
    for kind, path in fitted_semantic[1].items():
        copy = tmp_path / (kind + ".json"); copy.write_bytes(path.read_bytes()); models.append(copy)
    def altered(*args):
        result = original(*args)
        if changed == "model":
            raw = json.loads(models[0].read_text()); raw["definition"]["threshold"] = .123
            raw["sha256"] = digest(raw["definition"]); models[0].write_text(json.dumps(raw))
        return result
    output = tmp_path / "blocked"
    if changed == "corpus":
        original_load = training.load_wdc
        calls = []
        def load(path):
            manifest, sha, entries = original_load(path); calls.append(1)
            return manifest, sha if len(calls) == 1 else "0" * 64, entries
        monkeypatch.setattr(training, "load_wdc", load)
        with pytest.raises(ValueError, match="changed"):
            train_semantic_wdc(fitted_semantic[0], kind="semantic", encoder_path=tmp_path, output=output)
    else:
        monkeypatch.setattr(experiments, "measurements", altered)
        if changed == "encoder":
            import docify.semantic_encoder as encoder
            calls = []
            def verify(path):
                calls.append(1)
                if len(calls) > 1: raise ValueError("Encoder changed")
                return encoder_identity()
            monkeypatch.setattr(encoder, "verify_encoder", verify)
        with pytest.raises(ValueError, match="changed"):
            evaluate_wdc(fitted_semantic[0], model_paths=models, split="development", output=output, encoder_path=tmp_path)
    assert not output.exists()


def test_evaluation_partial_truth_memory_and_no_database(fitted_semantic, fake_backend, tmp_path, monkeypatch):
    import pymongo
    monkeypatch.setattr(pymongo, "MongoClient", lambda *a, **kw: pytest.fail("Attempted database access"))
    output = tmp_path / "evaluation"
    report = evaluate_wdc(fitted_semantic[0], model_paths=list(fitted_semantic[1].values()), split="test",
        output=output, overlap_policy="exclude", encoder_path=tmp_path, measure_memory=True)
    assert report["evaluated"]["table_pairs"] == 1 and len(report["excluded_pairs"]) == 1
    assert set(report["semantic_encoder_runs"]) == {"semantic", "semantic-rules"}
    assert len(report["methods"]) == 6
    for name in ("semantic", "semantic-rules"):
        assert report["methods"][name]["labeled_pairs"] == 4
        assert report["methods"][name]["unknown_pairs"] == 2
        assert report["python_scoring_peak_allocated_bytes"][name] > 0
    assert all(not json.loads(row)["confirmed"] for row in (output / "pair-results.jsonl").read_text().splitlines())


def test_missing_encoder_and_overlap_fail_before_labels(fitted_semantic, fake_backend, tmp_path, monkeypatch):
    import docify.wdc_experiments as experiments
    monkeypatch.setattr(experiments, "collect_pairs", lambda *a: pytest.fail("Read labels before guard"))
    kwargs = dict(model_paths=[fitted_semantic[1]["semantic"]], split="test", output=tmp_path / "blocked")
    with pytest.raises(ValueError, match="--encoder"): evaluate_wdc(fitted_semantic[0], **kwargs)
    with pytest.raises(ValueError, match="overlap"): evaluate_wdc(fitted_semantic[0], **kwargs, encoder_path=tmp_path)
    assert not kwargs["output"].exists()


@pytest.mark.parametrize("invalid", ["kind", "seed", "output"])
def test_training_input_guards(fitted_semantic, tmp_path, invalid):
    kwargs = dict(kind="semantic", seed=42, output=tmp_path / "new", encoder_path=tmp_path)
    if invalid == "kind": kwargs["kind"] = "unknown"
    elif invalid == "seed": kwargs["seed"] = True
    else: kwargs["output"] = fitted_semantic[0].parent
    with pytest.raises(ValueError): train_semantic_wdc(fitted_semantic[0], **kwargs)


def test_pinned_files_reject_wrong_size_bytes_and_symlinks(tmp_path, monkeypatch):
    import docify.semantic_encoder as encoder
    data = b"trusted"
    monkeypatch.setattr(encoder, "FILES", {"model.onnx": ("ignored", len(data), hashlib.sha256(data).hexdigest())})
    target = tmp_path / "model.onnx"
    for raw in (b"short", b"altered"):
        target.write_bytes(raw)
        with pytest.raises(ValueError): checked_bytes(tmp_path, "model.onnx")
    target.write_bytes(data)
    assert checked_bytes(tmp_path, "model.onnx") == data
    target.unlink(); (tmp_path / "other").write_bytes(data); target.symlink_to(tmp_path / "other")
    with pytest.raises(ValueError): checked_bytes(tmp_path, "model.onnx")


@pytest.mark.parametrize("mode", ["success", "truncated", "oversized", "wrong"])
def test_explicit_download_integrity_and_no_overwrite(tmp_path, monkeypatch, mode):
    import docify.semantic_encoder as encoder
    data = b"trusted"
    monkeypatch.setattr(encoder, "FILES", {"model.onnx": ("onnx/model.onnx", len(data), hashlib.sha256(data).hexdigest())})
    payload = data if mode == "success" else data[:-1] if mode == "truncated" else data + b"x" if mode == "oversized" else b"altered"
    urls = []
    def download(request, timeout):
        urls.append(request.full_url)
        return io.BytesIO(payload)
    monkeypatch.setattr(encoder.urllib.request, "urlopen", download)
    output = tmp_path / "encoder"
    if mode == "success":
        prepare_encoder(output)
        assert (output / "model.onnx").read_bytes() == data
        with pytest.raises(ValueError): prepare_encoder(output)
        assert len(urls) == 1
    else:
        with pytest.raises(ValueError): prepare_encoder(output)
        assert not output.exists()
    assert all(encoder.REVISION in url and "resolve/main" not in url for url in urls)


def test_attention_mask_mean_pool_l2_and_empty_evidence():
    np = pytest.importorskip("numpy")
    encoder = MiniLMEncoder.__new__(MiniLMEncoder)
    encoder.np = np
    encoder.details = {"embedding_seconds": 0., "encoded_documents": 0, "tokens_after_truncation": 0}
    encoder.tokenizer = SimpleNamespace(encode=lambda text: SimpleNamespace(ids=[1, 2, 0], attention_mask=[1, 1, 0], type_ids=[0, 0, 0]))
    hidden = np.zeros((1, 3, 384), dtype=np.float32)
    hidden[0, 0, 0] = 2; hidden[0, 1, 1] = 2; hidden[0, 2, :] = 999
    encoder.session = SimpleNamespace(run=lambda *a: [hidden])
    vectors = encoder.encode(["example", "example", ""])
    assert vectors["example"][:2] == pytest.approx([1 / math.sqrt(2)] * 2)
    assert vectors["example"][2:] == (0.,) * 382 and vectors[""] == (0.,) * 384
    assert encoder.details["encoded_documents"] == 1 and encoder.details["tokens_after_truncation"] == 2


def test_reject_runtime_preinitialized_without_telemetry_switch(monkeypatch, tmp_path):
    import docify.semantic_encoder as encoder
    monkeypatch.setattr(encoder, "checked_bytes", lambda *a: b"test")
    monkeypatch.setitem(sys.modules, "onnxruntime", SimpleNamespace())
    monkeypatch.delenv("ORT_DISABLE_TELEMETRY", raising=False)
    with pytest.raises(ValueError, match="Restart this process"):
        MiniLMEncoder(tmp_path)


def test_telemetry_disabled_before_import_and_session(monkeypatch, tmp_path):
    import builtins
    import docify.semantic_encoder as encoder
    np = pytest.importorskip("numpy")
    events = []
    class Tokenizer:
        @classmethod
        def from_str(cls, text): return cls()
        def enable_truncation(self, **kwargs): assert kwargs == {"max_length": 256}
        def enable_padding(self, **kwargs): pass
    class Session:
        def __init__(self, *a, **kw):
            assert events == ["import", "disabled"]
            assert kw["providers"] == ["CPUExecutionProvider"]
            events.append("session")
        def get_inputs(self): return [SimpleNamespace(name=n) for n in ("input_ids", "attention_mask", "token_type_ids")]
    ort = SimpleNamespace(disable_telemetry_events=lambda: events.append("disabled"), SessionOptions=SimpleNamespace,
        ExecutionMode=SimpleNamespace(ORT_SEQUENTIAL=1), InferenceSession=Session)
    original_import = builtins.__import__
    def guarded(name, *a, **kw):
        if name == "onnxruntime":
            assert os.environ.get("ORT_DISABLE_TELEMETRY") == "1"
            events.append("import"); return ort
        if name == "tokenizers": return SimpleNamespace(Tokenizer=Tokenizer)
        return original_import(name, *a, **kw)
    monkeypatch.delitem(sys.modules, "onnxruntime", raising=False)
    monkeypatch.delenv("ORT_DISABLE_TELEMETRY", raising=False)
    monkeypatch.setattr(encoder, "checked_bytes", lambda *a: b"test")
    monkeypatch.setattr(encoder.importlib.metadata, "version", lambda name: "test")
    monkeypatch.setattr(builtins, "__import__", guarded)
    runtime = MiniLMEncoder(tmp_path)
    assert events == ["import", "disabled", "session"]
    assert runtime.details["telemetry_disabled_before_runtime_import"] is True


def test_semantic_cli_help_and_missing_encoder(fitted_semantic, tmp_path):
    result = subprocess.run([sys.executable, "-m", "docify.cli", "train-semantic-wdc", "--help"], capture_output=True, text=True)
    assert result.returncode == 0 and "semantic-rules" in result.stdout
    result = subprocess.run([sys.executable, "-m", "docify.cli", "evaluate-wdc", "--manifest", str(fitted_semantic[0]),
        "--model", str(fitted_semantic[1]["semantic"]), "--split", "development", "--output", str(tmp_path / "blocked")], capture_output=True, text=True)
    assert result.returncode == 2 and "--encoder" in result.stderr


@pytest.mark.skipif(not os.environ.get("DOCIFY_TEST_ENCODER"), reason="Set DOCIFY_TEST_ENCODER to an explicitly prepared pinned encoder; no test downloads")
def test_real_pinned_encoder_offline_replay_and_synonyms():
    os.environ["ORT_DISABLE_TELEMETRY"] = "1"
    pytest.importorskip("onnxruntime"); pytest.importorskip("tokenizers")
    path = Path(os.environ["DOCIFY_TEST_ENCODER"])
    assert verify_encoder(path) == encoder_identity()
    encoder = MiniLMEncoder(path)
    values = encoder.encode(["car", "automobile", "volcano", "", "word " * 819])
    assert len(values["car"]) == 384 and math.fsum(v * v for v in values["car"]) == pytest.approx(1.)
    assert cosine(values["car"], values["automobile"]) > cosine(values["car"], values["volcano"])
    assert encoder.details["tokens_after_truncation"] <= 4 * MAX_TOKENS
    replay = MiniLMEncoder(path).encode(["car", "automobile", "volcano", "", "word " * 819])
    assert values == replay
