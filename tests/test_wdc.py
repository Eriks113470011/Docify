import builtins
from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path
import stat
import subprocess
import sys
import zipfile

import pytest

from docify.matching_model import load_model
from docify.wdc_data import (archive_entries, candidates, collect_pairs, load_wdc, parse_table, prepare_wdc)
from docify.wdc_experiments import evaluate_wdc, load_pair_model, measurements, pair_metrics, train_wdc
from wdc_support import alter_labels, members, table, write_zip


@pytest.fixture
def prepared(tmp_path):
    archive = write_zip(tmp_path / "input.zip")
    output = tmp_path / "corpus"
    report = prepare_wdc(archive, output=output)
    return output / "manifest.json", report


@pytest.fixture(scope="module")
def fitted(tmp_path_factory):
    pytest.importorskip("sklearn")
    root = tmp_path_factory.mktemp("wdc-models")
    archive = write_zip(root / "input.zip")
    output = root / "corpus"; prepare_wdc(archive, output=output)
    manifest = output / "manifest.json"
    models, reports = [], []
    for kind in ("logistic", "gradient-boosting"):
        target = root / kind
        reports.append(train_wdc(manifest, kind=kind, output=target))
        models.append(target / "model.json")
    return manifest, models, reports


def test_preparation_preserves_archive_splits_and_detects_overlap(prepared, tmp_path):
    manifest, report = prepared
    assert (manifest.parent / "archive.zip").read_bytes() == (tmp_path / "input.zip").read_bytes()
    assert report["test_pairs_overlapping_train_or_development"] == ["overlap"]
    assert report["splits"]["train"]["table_pairs"] == 2
    assert report["splits"]["development"]["table_pairs"] == 1
    assert report["splits"]["test"]["table_pairs"] == 2
    load_wdc(manifest)
    with pytest.raises(ValueError, match="never overwritten"):
        prepare_wdc(tmp_path / "input.zip", output=manifest.parent)


@pytest.mark.parametrize("change", ["escape", "absolute", "backslash", "unexpected", "symlink", "duplicate", "expanded", "compressed", "badzip"])
def test_unsafe_zip_rejected(change, monkeypatch):
    import docify.wdc_data as data
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as z:
        name = {"escape": "../escape.csv", "absolute": "/absolute.csv", "backslash": "train\\bad.csv"}.get(change, "unexpected.txt")
        if change in {"expanded", "compressed"}: name = "train/webtables/x.csv"
        if change == "symlink":
            info = zipfile.ZipInfo("train/webtables/x.csv"); info.create_system = 3; info.external_attr = (stat.S_IFLNK | 0o777) << 16
            z.writestr(info, "../../escape")
        else:
            z.writestr(name, "a\nx\n")
            if change == "duplicate":
                with pytest.warns(UserWarning): z.writestr(name, "b")
    raw = stream.getvalue()
    if change == "expanded": monkeypatch.setattr(data, "MAX_EXPANDED", 1)
    if change == "compressed": monkeypatch.setattr(data, "MAX_ARCHIVE", 1)
    if change == "badzip": raw = b"not a zip"
    with pytest.raises(ValueError): archive_entries(raw)


@pytest.mark.parametrize("change", ["path", "hash", "member", "version", "duplicate-case", "missing-split"])
def test_pinned_manifest_rejects_changes(prepared, change):
    path, _ = prepared
    raw = json.loads(path.read_text())
    if change == "path": raw["archive"]["path"] = "../input.zip"
    elif change == "hash": raw["archive"]["sha256"] = "0" * 64
    elif change == "member": raw["cases"][0]["source"]["sha256"] = "0" * 64
    elif change == "version": raw["format_version"] = True
    elif change == "duplicate-case": raw["cases"].append(deepcopy(raw["cases"][0]))
    else: raw["cases"] = [c for c in raw["cases"] if c["split"] != "test"]
    path.write_text(json.dumps(raw))
    with pytest.raises(ValueError): load_wdc(path)


@pytest.mark.parametrize("raw", [b'a,b\nx\n', b'a,b\n"unterminated', b'a,b\n', b''])
def test_bad_csv_table_rejected(raw):
    with pytest.raises(ValueError): parse_table(raw)


@pytest.mark.parametrize("change", ["duplicate", "index", "header", "label", "unknown-table", "missing-table", "csv-columns"])
def test_invalid_pair_annotations(tmp_path, change):
    entries = members()
    def mutate(rows):
        if change == "duplicate": rows.append(rows[1])
        elif change == "index": rows[1][2] = "99"
        elif change == "header": rows[1][1] = "wrong"
        elif change == "label": rows[1][-1] = "2"
        elif change == "unknown-table": rows[1][0] = "unknown"
        elif change == "missing-table": rows[:] = [rows[0]] + [r for r in rows[1:] if r[0] != "alpha"]
        else: rows[0][0] = "bad-column"
    alter_labels(entries, "train", mutate)
    archive = write_zip(tmp_path / "input.zip", entries); output = tmp_path / "prepared"
    prepare_wdc(archive, output=output)
    manifest, _, files = load_wdc(output / "manifest.json")
    with pytest.raises(ValueError): collect_pairs(manifest, files, "train")


def test_partial_labels_do_not_create_negative_examples(prepared):
    manifest, _, files = load_wdc(prepared[0])
    cases = collect_pairs(manifest, files, "development")
    case = cases[0]
    assert len(case.labels) == 4 and len(candidates(case)) == 6
    scores = {case.spec.table_name: {key: 1. for key in candidates(case)}}
    rows, result = measurements(cases, scores, .5, "test")
    assert len(rows) == result["labeled_pairs"] == 4
    assert result["unknown_pairs"] == result["unknown_positive_proposals_requiring_review"] == 2
    assert result["precision"]["denominator"] == 4
    assert result["all_positive_proposals_requiring_review"] == 6
    assert result["positive_pair_recall_at_3"]["denominator"] == 2
    assert all(row["confirmed"] is False for row in rows)
    assert pair_metrics([])["precision"]["value"] is None


def test_cross_role_table_overlap(tmp_path):
    entries = members()
    entries["valid/dbpedia_tables/gamma.csv"] = entries["train/webtables/beta.csv"]
    with pytest.raises(ValueError, match="Development table bytes overlap"):
        prepare_wdc(write_zip(tmp_path / "input.zip", entries), output=tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_changed_pair_model_prevents_evaluation_publication(fitted, tmp_path, monkeypatch):
    import docify.wdc_experiments as experiment
    path = tmp_path / "model.json"; path.write_bytes(fitted[1][0].read_bytes())
    original = experiment.measurements
    def changed(*args, **kwargs):
        value = original(*args, **kwargs)
        payload = json.loads(path.read_text()); payload["definition"]["threshold"] = .123
        path.write_text(json.dumps(payload))
        return value
    monkeypatch.setattr(experiment, "measurements", changed)
    with pytest.raises(ValueError, match="checksum"):
        evaluate_wdc(fitted[0], model_paths=[path], split="test", overlap_policy="exclude", output=tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_duplicate_headers_and_many_to_one_positives_preserved(tmp_path):
    entries = members()
    entries["train/webtables/alpha.csv"] = table(["Name", "Name", "note"], [["Ada", "Lovelace", "text"]])
    def mutate(rows):
        for row in rows[1:]:
            if row[0] != "alpha": continue
            row[1] = ["Name", "Name", "note"][int(row[2])]
        rows[2][3] = "record_id"; rows[2][4] = "0"  # Two distinct source columns share a positive target.
    alter_labels(entries, "train", mutate)
    archive = write_zip(tmp_path / "input.zip", entries); output = tmp_path / "prepared"
    prepare_wdc(archive, output=output)
    manifest, _, files = load_wdc(output / "manifest.json")
    case = next(c for c in collect_pairs(manifest, files, "train") if c.spec.table_name == "alpha")
    assert case.left_headers[:2] == ["Name", "Name"]
    assert case.labels[0, 0] == case.labels[1, 0] == 1
    assert len(candidates(case)) == 6


@pytest.mark.parametrize("kind", ["logistic", "gradient-boosting"])
def test_actual_pair_fits_and_model_format(fitted, kind, tmp_path):
    manifest, models, reports = fitted
    index = ["logistic", "gradient-boosting"].index(kind)
    report = reports[index]
    model = load_pair_model(models[index])
    assert model.definition.parameters.kind == kind
    assert report["training_pairs"] == 8
    assert report["train"]["positive_labels"] == 4
    assert report["portable_max_abs_error"] < 1e-9
    assert len(report["threshold_trials"]) == 21
    assert report["threshold"] in [i / 20 for i in range(21)]
    with pytest.raises(ValueError): load_model(models[index])
    with pytest.raises(ValueError, match="never overwritten"):
        train_wdc(manifest, kind=kind, output=models[index].parent)
    payload = json.loads(models[index].read_text()); payload["definition"]["threshold"] = .123
    bad = tmp_path / "changed.json"; bad.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="checksum"): load_pair_model(bad)


def test_overlap_fails_before_test_label_parsing(fitted, tmp_path, monkeypatch):
    import docify.wdc_experiments as experiment
    monkeypatch.setattr(experiment, "collect_pairs", lambda *args: pytest.fail("Test labels parsed before overlap decision"))
    with pytest.raises(ValueError, match="overlap"):
        evaluate_wdc(fitted[0], model_paths=fitted[1], split="test", output=tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_frozen_comparison_excludes_overlap_and_needs_no_sklearn(fitted, tmp_path, monkeypatch):
    import pymongo
    monkeypatch.setattr(pymongo, "MongoClient", lambda *a, **kw: pytest.fail("Tried MongoDB"))
    original = builtins.__import__
    def guarded(name, *args, **kwargs):
        if name.split(".")[0] in {"sklearn", "numpy", "pickle", "joblib"}: pytest.fail(f"Inference imported {name}")
        return original(name, *args, **kwargs)
    monkeypatch.setattr(builtins, "__import__", guarded)
    output = tmp_path / "out"
    report = evaluate_wdc(fitted[0], model_paths=fitted[1], split="test", output=output, overlap_policy="exclude")
    assert report["official_selected_split"]["table_pairs"] == 2
    assert report["evaluated"]["table_pairs"] == 1
    assert [c["table_pair"] for c in report["excluded_pairs"]] == ["overlap"]
    assert set(report["methods"]) == {"exact", "name", "aliases", "hybrid", "logistic", "gradient-boosting"}
    assert all(value["labeled_pairs"] == 4 for value in report["methods"].values())
    assert "conversion" not in report and "type_inference_accuracy" not in report
    assert report["uses_selection_sources"] is False
    assert report["peak_process_rss_bytes"] > 0
    text = "".join(p.read_text() for p in output.iterdir())
    assert "private business value" not in text
    assert "column_name_left" not in text
    with pytest.raises(ValueError, match="never overwritten"):
        evaluate_wdc(fitted[0], model_paths=fitted[1], split="test", output=output)


def test_test_labels_never_used_for_fitting(fitted, tmp_path, monkeypatch):
    import docify.wdc_experiments as experiment
    entries = members(); entries["test/test_correspondences.csv"] = b'invalid test labels'
    archive = write_zip(tmp_path / "changed.zip", entries); output = tmp_path / "changed"
    prepare_wdc(archive, output=output)
    seen = []
    original = experiment.collect_pairs
    def collect(manifest, files, split):
        seen.append(split)
        return original(manifest, files, split)
    monkeypatch.setattr(experiment, "collect_pairs", collect)
    target = tmp_path / "fit"
    import pymongo
    monkeypatch.setattr(pymongo, "MongoClient", lambda *a, **kw: pytest.fail("Training tried MongoDB"))
    train_wdc(output / "manifest.json", kind="logistic", output=target)
    new = load_pair_model(target / "model.json").definition
    old = load_pair_model(fitted[1][0]).definition
    assert seen == ["train", "development"]
    assert new.parameters == old.parameters and new.threshold == old.threshold
    assert new.archive_sha256 != old.archive_sha256


def test_changed_archive_prevents_training_publication(prepared, tmp_path, monkeypatch):
    pytest.importorskip("sklearn")
    import docify.wdc_experiments as experiment
    original = experiment.measurements
    def altered(*args, **kwargs):
        value = original(*args, **kwargs)
        (prepared[0].parent / "archive.zip").write_bytes(b"changed during fit")
        return value
    monkeypatch.setattr(experiment, "measurements", altered)
    with pytest.raises(ValueError, match="SHA-256"):
        train_wdc(prepared[0], kind="logistic", output=tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_cli_preparation_training_evaluation(tmp_path):
    pytest.importorskip("sklearn")
    def cli(*args):
        return subprocess.run([sys.executable, "-m", "docify.cli", *map(str, args)], capture_output=True, text=True)
    archive = write_zip(tmp_path / "input.zip"); data = tmp_path / "corpus"; model = tmp_path / "model"
    result = cli("prepare-wdc", "--archive", archive, "--output", data)
    assert result.returncode == 0, result.stderr
    result = cli("train-wdc", "--manifest", data / "manifest.json", "--model", "logistic", "--output", model)
    assert result.returncode == 0, result.stderr
    result = cli("evaluate-wdc", "--manifest", data / "manifest.json", "--model", model / "model.json", "--split", "test", "--output", tmp_path / "blocked")
    assert result.returncode == 2 and not (tmp_path / "blocked").exists()
    result = cli("evaluate-wdc", "--manifest", data / "manifest.json", "--model", model / "model.json", "--split", "test", "--overlap-policy", "exclude", "--output", tmp_path / "out")
    assert result.returncode == 0, result.stderr
    assert "| logistic |" in result.stdout and "excluded: 1" in result.stdout
