import builtins
from copy import deepcopy
import json

import pytest

from docify.inference import profile_dataset
from docify.matching_model import (Definition, FEATURES, MAX_MODEL_BYTES, Parameters, Policy,
    Provenance, digest, feature_hash, load_model, predict_mappings, score, seal, vector)
from docify.models import TargetSchema
from docify.parsers import parse_file


def definition(**changes):
    def identity(group, char):
        return dict(case_id=group, source_group=group, source_sha256=char * 64,
                    schema_sha256="c" * 64, labels_sha256="d" * 64, data_kind="synthetic")
    value = Definition(features=list(FEATURES), feature_sha256=feature_hash(),
        parameters=Parameters(kind="logistic", coefficients=[8., 0., 0., 0.], intercept=-4.),
        policy=Policy(threshold=0.8), provenance=Provenance(manifest_sha256="e" * 64, seed=42,
            sklearn_version="test", minimum_precision=0.95,
            train=[identity("train", "a")], development=[identity("dev", "b")]))
    return value.model_copy(update=changes)


def save(tmp_path, payload):
    path = tmp_path / "model.json"
    path.write_text(json.dumps(payload))
    return path


def test_json_runtime_without_training_dependencies(tmp_path, monkeypatch):
    path = save(tmp_path, seal(definition()))
    original = builtins.__import__
    def guarded(name, *args, **kwargs):
        if name.split(".")[0] in {"sklearn", "numpy", "joblib", "pickle"}:
            pytest.fail(f"Runtime imported {name}")
        return original(name, *args, **kwargs)
    monkeypatch.setattr(builtins, "__import__", guarded)
    model = load_model(path)
    profile = profile_dataset(parse_file("one.json", b'[{"id":"A-001"}]', "one"))
    schema = TargetSchema.model_validate({"fields": [{"name": "id"}]})
    result = predict_mappings([profile], schema, model.definition)
    assert result[0]["target"] == "id"
    assert result[0]["confirmed"] is False
    assert result[0]["review_required"] is False
    assert score(model.definition.parameters, [1., 0., 1., 1.]) == pytest.approx(0.9820137900379085)


@pytest.mark.parametrize("mutation", ["checksum", "features", "implementation", "boolean-version", "missing-version",
    "missing-format", "extra", "coefficients", "provenance", "nonfinite"])
def test_reject_invalid_model(tmp_path, mutation):
    payload = seal(definition())
    if mutation == "checksum": payload["definition"]["policy"]["threshold"] = 0.1
    elif mutation == "features": payload["definition"]["features"].reverse()
    elif mutation == "implementation": payload["definition"]["feature_sha256"] = "0" * 64
    elif mutation == "boolean-version": payload["format_version"] = True
    elif mutation == "missing-version": del payload["format_version"]
    elif mutation == "missing-format": del payload["format"]
    elif mutation == "extra": payload["execute"] = "arbitrary module"
    elif mutation == "coefficients": payload["definition"]["parameters"]["coefficients"] = [1.]
    elif mutation == "provenance": payload["definition"]["provenance"]["development"] = deepcopy(payload["definition"]["provenance"]["train"])
    elif mutation == "nonfinite": payload["definition"]["parameters"]["intercept"] = float("nan")
    if mutation not in {"checksum", "nonfinite"}:
        payload["sha256"] = digest(payload["definition"])
    with pytest.raises(ValueError): load_model(save(tmp_path, payload))


def test_reject_non_json_duplicate_keys_and_size(tmp_path):
    path = tmp_path / "model.json"
    for raw in (b'\x80\x04pickle', b'{"format":1,"format":2}', b'x' * (MAX_MODEL_BYTES + 1)):
        path.write_bytes(raw)
        with pytest.raises(ValueError): load_model(path)


@pytest.mark.parametrize("mutation", ["cycle", "shared", "index", "unreachable", "leaf", "feature", "depth"])
def test_tree_structure_is_bounded(mutation):
    leaf = dict(left=-1, right=-1, feature=-2, threshold=-2., value=1.)
    branch = dict(left=1, right=2, feature=0, threshold=0.5, value=0.)
    tree = [branch, deepcopy(leaf), deepcopy(leaf)]
    if mutation == "cycle": tree[0]["left"] = 0
    elif mutation == "shared": tree[0]["right"] = 1
    elif mutation == "index": tree[0]["right"] = 30
    elif mutation == "unreachable": tree.append(deepcopy(leaf))
    elif mutation == "leaf": tree[1]["feature"] = 0
    elif mutation == "feature": tree[0]["feature"] = -1
    else:
        tree = []
        for i in range(5):
            tree += [dict(left=2*i+2, right=2*i+1, feature=0, threshold=0.5, value=0.), deepcopy(leaf)]
        tree += [deepcopy(leaf)]
    with pytest.raises(ValueError): Parameters(kind="gradient-boosting", trees=[tree])


def test_float32_tree_boundary_and_extreme_sigmoid():
    model = Parameters(kind="gradient-boosting", trees=[[
        dict(left=1, right=2, feature=0, threshold=0.5, value=0.),
        dict(left=-1, right=-1, feature=-2, threshold=-2., value=-2.),
        dict(left=-1, right=-1, feature=-2, threshold=-2., value=2.)]])
    assert score(model, [0.500000001, 0., 0., 0.]) < 0.5
    assert score(model, [0.50001, 0., 0., 0.]) > 0.5
    assert score(Parameters(kind="logistic", coefficients=[0.] * 4, intercept=-1e6), [0.] * 4) == 0
    assert score(Parameters(kind="logistic", coefficients=[0.] * 4, intercept=1e6), [0.] * 4) == 1


@pytest.mark.parametrize("values", [[1., 0.], [True, 0., 0., 0.], [float("inf"), 0., 0., 0.], [-1., 0., 0., 0.]])
def test_invalid_feature_vectors(values):
    with pytest.raises(ValueError): score(definition().parameters, values)
    if len(values) == 4:
        with pytest.raises(ValueError): vector(dict(zip(FEATURES, values)))


def test_review_ties_collisions_warnings_and_cache_isolation():
    profile = profile_dataset(parse_file("one.json", b'[{"id":"001", "other_id":"002"}]', "one"))
    schema = TargetSchema.model_validate({"fields": [{"name": "id"}, {"name": "other_id"}]})
    constant = Parameters(kind="logistic", coefficients=[0.] * 4, intercept=4.)
    model = definition(parameters=constant)
    cache = {}
    result = predict_mappings([profile], schema, model, score_cache=cache)
    assert all(r["target"] == "id" and r["review_required"] and not r["confirmed"] for r in result)
    assert all("Several" in r["reason"] for r in result)
    negative = definition(parameters=Parameters(kind="logistic", coefficients=[0.] * 4, intercept=-4.))
    assert all(r["target"] is None for r in predict_mappings([profile], schema, negative, score_cache=cache))
    one_schema = TargetSchema.model_validate({"fields": [{"name": "id"}]})
    profile["fields"] = [profile["fields"][0]]
    profile["fields"][0]["warnings"] = ["Mixed values"]
    assert predict_mappings([profile], one_schema, model)[0]["review_required"]
    review_only = definition(policy=Policy(threshold=0., review_only=True))
    assert predict_mappings([profile], one_schema, review_only)[0]["target"] is None
