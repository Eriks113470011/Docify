from copy import deepcopy
import json
from pathlib import Path

import pytest

from docify.benchmark_protocol import model_inventory
from docify.external_benchmark import benchmark_external
from docify.external_matching import sampled_entries
from docify.matching_model import digest
from docify.measurement_features import QUANTITY_FEATURES, UNIT_FEATURES, describe_header, measurement_vector
from docify.measurement_matching import KINDS, feature_names, load_measurement_model, measurement_matrices, measurement_scores
from docify.measurement_training import train_measurements
from docify.text_matching import load_text_model
from docify.text_training import train_text_wdc
from docify.wdc_data import collect_pairs, load_wdc, prepare_wdc
from docify.wdc_experiments import load_benchmark_model, score_benchmark_model
from wdc_support import alter_labels, members, write_zip


@pytest.mark.parametrize("header,unit", [("Area (km²)", ("area", "km2")), ("areaSqMi", ("area", "mi2")),
    ("Surface square metres", ("area", "m2")), ("volume (ft^3)", ("volume", "ft3")),
    ("Depth (meters)", ("length", "m")), ("Weight (pounds)", ("mass", "lb")),
    ("Distance (kilometres)", ("length", "km")), ("Length (inches)", ("length", "in"))])
def test_explicit_units_and_aliases(header, unit):
    assert describe_header(header)["unit"] == unit


@pytest.mark.parametrize("header", ["Name", "Customer", "ENTITY", "odd_field", "Altitude (m?tres)", "Speed (km/h)", "Weight kg per year"])
def test_unknown_units_are_not_incompatibility(header):
    own = dict(zip(UNIT_FEATURES, measurement_vector(header, "Area (km2)", units=True, quantity=False)))
    assert own["unit_both_known"] == own["unit_scale_difference"] == own["unit_dimension_difference"] == 0
    assert own["unit_one_known"] == 1


def test_ambiguity_does_not_pick_one_convenient_unit():
    assert describe_header("M")["unit"] is None
    assert describe_header("Height (m) and distance (ft)")["unit"] is None
    assert describe_header("Area (km2) and Weight (kg)")["unit_ambiguous"]
    vector = dict(zip(UNIT_FEATURES, measurement_vector("M", "Height (m)", units=True, quantity=False)))
    assert vector["unit_ambiguous"] == 1 and vector["unit_both_known"] == 0


@pytest.mark.parametrize("left,right,feature", [("Area (sq km)", "areaSqMi", "unit_scale_difference"),
    ("Area (km2)", "Height (m)", "unit_dimension_difference"), ("Depth (metres)", "Height (m)", "unit_equal")])
def test_units_distinguish_equality_scale_and_dimension(left, right, feature):
    result = dict(zip(UNIT_FEATURES, measurement_vector(left, right, units=True, quantity=False)))
    assert result[feature] == 1
    assert sum(result[k] for k in ("unit_equal", "unit_scale_difference", "unit_dimension_difference")) == 1


def test_quantities_and_qualifiers_preserve_real_distinctions():
    def compare(a,b): return dict(zip(QUANTITY_FEATURES, measurement_vector(a,b,units=False,quantity=True)))
    assert compare("Population", "PopulatedPlace/populationDensity")["quantity_conflict"] == 1
    assert compare("populationDensitySqMi", "Population Density (Sq. Km.)")["quantity_equal"] == 1
    assert compare("City population", "populationMetro")["qualifier_conflict"] == 1
    assert compare("Average length", "Maximum length")["qualifier_conflict"] == 1
    assert compare("Total area", "area")["qualifier_missing_on_one_side"] == 1
    assert compare("Net weight", "Gross weight")["qualifier_conflict"] == 1
    assert compare("Mean maximum depth", "Average depth")["qualifier_ambiguous"] == 1
    assert compare("Mean maximum depth", "Average depth")["qualifier_conflict"] == 0
    assert compare("Name", "label")["quantity_conflict"] == 0


@pytest.fixture(scope="module")
def fitted(tmp_path_factory):
    pytest.importorskip("sklearn")
    root = tmp_path_factory.mktemp("measurements")
    prepare_wdc(write_zip(root / "data.zip"), output=root / "corpus")
    manifest = root / "corpus/manifest.json"
    train_text_wdc(manifest, kind="tfidf", output=root / "base")
    base = root / "base/model.json"
    report = train_measurements(manifest, base_model_path=base, output=root / "models")
    return manifest, base, root / "models", report


def test_all_ablations_portable_models_provenance_and_frozen_base(fitted):
    manifest_path, base_path, output, report = fitted
    manifest, _, entries = load_wdc(manifest_path)
    entries, _ = sampled_entries(manifest, entries, "development", [], 20)
    cases = collect_pairs(manifest, entries, "development")
    base = load_text_model(base_path)
    models, inventory = model_inventory([output / kind / "model.json" for kind in KINDS])
    assert [m["kind"] for m in inventory] == list(KINDS)
    assert [len(model.definition.features) for model in models] == [6, 12, 17, 23]
    for model in models:
        assert model.definition.base_model == base
        assert model.definition.train == base.definition.train
        assert model.definition.development == base.definition.development
        assert score_benchmark_model(cases, entries, model) == measurement_scores(cases, entries, model.definition)
        assert report["models"][model.definition.kind]["portable_probability_max_abs_error"] < 1e-9
    state = json.loads((output / "run-state.json").read_text())
    design = json.loads((output / "feature-design.json").read_text())
    assert state["status"] == "complete" and state["design_sha256"] == design["sha256"] == digest(design["definition"])
    assert report["frozen_tfidf_development"]["labeled_pairs"] == 4
    with pytest.raises(ValueError, match="never overwritten"):
        train_measurements(manifest_path, base_model_path=base_path, output=output)


@pytest.mark.parametrize("change", ["checksum", "base-checksum", "features", "dimensions", "nan", "provenance"])
def test_corrupt_measurement_models_rejected(fitted, tmp_path, change):
    payload = json.loads((fitted[2] / "tfidf-measurements/model.json").read_text())
    d = payload["definition"]
    if change == "checksum": payload["sha256"] = "0"*64
    elif change == "base-checksum": d["base_model"]["sha256"] = "0"*64
    elif change == "features": d["features"].reverse()
    elif change == "dimensions": d["coefficients"].pop()
    elif change == "nan": d["coefficients"][0] = float("nan")
    elif change == "provenance": d["train"][0]["case_id"] = "changed"
    if change not in {"checksum", "nan"}: payload["sha256"] = digest(d)
    path = tmp_path / "model.json"; path.write_text(json.dumps(payload))
    with pytest.raises(ValueError): load_measurement_model(path)


def test_sample_contract_and_legacy_runner_guard(fitted, tmp_path):
    from docify.wdc_experiments import evaluate_wdc
    path = fitted[2] / "tfidf-measurements/model.json"
    with pytest.raises(ValueError, match="sample rows"):
        benchmark_external(fitted[0], model_paths=[path], resources=tmp_path / "missing", output=tmp_path / "run", sample_rows=10)
    with pytest.raises(ValueError, match="benchmark-external"):
        evaluate_wdc(fitted[0], model_paths=[path], output=tmp_path / "legacy", split="development")
    manifest, _, entries = load_wdc(fitted[0])
    cases = collect_pairs(manifest, entries, "development")
    with pytest.raises(ValueError, match="shared capped"):
        measurement_matrices(cases, entries, load_text_model(fitted[1]), "tfidf-control", 1)


def test_no_test_label_parsing_and_training_only_classifier_rows(fitted, tmp_path, monkeypatch):
    from docify import measurement_training as training
    from sklearn.linear_model import LogisticRegression
    requested, shapes = [], []
    collect, fit = training.collect_pairs, LogisticRegression.fit
    def checked_collect(manifest, entries, split):
        requested.append(split)
        assert split in {"train", "development"}
        assert (tmp_path / "fit/feature-design.json").is_file()
        return collect(manifest, entries, split)
    def checked_fit(self, x, y, **kwargs):
        shapes.append((len(x),len(y)))
        assert len(y) == 8  # explicit train labels; no development or unknown rows
        return fit(self,x,y,**kwargs)
    monkeypatch.setattr(training, "collect_pairs", checked_collect)
    monkeypatch.setattr(LogisticRegression, "fit", checked_fit)
    report = train_measurements(fitted[0], base_model_path=fitted[1], output=tmp_path / "fit")
    assert requested == ["train", "development"] and shapes == [(8,8)]*4
    assert len(report["models"]) == 4


def test_training_deterministic_and_does_not_overwrite_base(fitted, tmp_path):
    before = fitted[1].read_bytes()
    second = train_measurements(fitted[0], base_model_path=fitted[1], output=tmp_path / "fit")
    assert {k:v["model_sha256"] for k,v in second["models"].items()} == {k:v["model_sha256"] for k,v in fitted[3]["models"].items()}
    assert fitted[1].read_bytes() == before


def test_native_external_worker_accepts_measurement_model(fitted, tmp_path):
    import os
    resource = os.environ.get("DOCIFY_TEST_EXTERNAL_RESOURCES")
    if not resource: pytest.skip("Set prepared external resources for native integration")
    report = benchmark_external(fitted[0], resources=Path(resource), model_paths=[fitted[2]/"tfidf-measurements/model.json"],
        external_methods=["valentine-coma-values"], output=tmp_path/"run", modes=["cold-process","warm-session"], repeats=2, warmups=1)
    assert set(report["methods"]) == {"tfidf-measurements","valentine-coma-values"}
    assert report["evaluated"]["labeled_pairs"] == 4
