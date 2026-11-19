from copy import deepcopy
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from docify.evaluation import load_manifest
from docify.matching_data import collect, metrics, training_pairs
from docify.matching_model import load_model, seal
from docify.model_evaluation import evaluate_model
from docify.training import choose_policy, train_model
from test_matching_model import definition

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "evaluation" / "training-demo.json"


def corpus(tmp_path):
    directory = tmp_path / "evaluation"
    shutil.copytree(MANIFEST.parent, directory)
    return directory / MANIFEST.name


def rewrite(path, payload):
    for case in payload["cases"]:
        for key in ("source", "schema_file", "labels"):
            item = case[key]
            item["sha256"] = hashlib.sha256((path.parent / item["path"]).read_bytes()).hexdigest()
    path.write_text(json.dumps(payload))


@pytest.fixture(scope="module")
def trained(tmp_path_factory):
    pytest.importorskip("sklearn")
    root = tmp_path_factory.mktemp("trained")
    result = {}
    for kind in ("logistic", "gradient-boosting"):
        output = root / kind
        report = train_model(MANIFEST, kind=kind, output=output)
        result[kind] = (output / "model.json", report)
    return result


@pytest.mark.parametrize("kind", ["logistic", "gradient-boosting"])
def test_fit_export_evaluation_and_reports(trained, kind, tmp_path, monkeypatch):
    import pymongo
    monkeypatch.setattr(pymongo, "MongoClient", lambda *a, **kw: pytest.fail("Tried MongoDB"))
    path, training = trained[kind]
    model = load_model(path)
    assert training["portable_max_abs_error"] <= 1e-9
    assert training["training_pairs"] == {"positive": 9, "negative": 41, "total": 50}
    assert training["train"]["source_groups"] == 2
    assert training["development"]["source_groups"] == 1
    assert len(training["threshold_trials"]) == 21
    assert {i.source_group for i in model.definition.provenance.train} == {"synthetic-orders-v1", "synthetic-devices-v1"}
    output = tmp_path / "evaluation"
    report = evaluate_model(MANIFEST, model_path=path, split="test", output=output)
    assert report["sources"]["records"] == 9
    assert report["sources"]["fields"] == 12
    assert report["conversion"]["oracle"]["row_accuracy"]["value"] == 1.
    assert set(report["mapping"]) == {"exact", "name", "aliases", "hybrid", kind}
    assert report["uses_selection_sources"] is False
    assert all(value["all_record_accuracy"]["denominator"] == 9 for value in report["conversion"].values())
    rows = [json.loads(line) for line in (output / "field-results.jsonl").read_text().splitlines()]
    assert len(rows) == 60 and all(not row["confirmed"] for row in rows)
    assert all(row["split"] == "test" for row in rows)
    text = "".join(p.read_text() for p in output.iterdir())
    assert "River atlas" not in text and "sensor checked" not in text
    assert report["peak_process_rss_bytes"] > 0
    assert all(value >= 0 for value in report["prediction_seconds"].values())
    with pytest.raises(ValueError, match="never overwritten"):
        evaluate_model(MANIFEST, model_path=path, split="test", output=output)
    with pytest.raises(ValueError, match="never overwritten"):
        train_model(MANIFEST, kind=kind, output=path.parent)


def test_weights_use_only_train_test_labels_not_parsed(trained, tmp_path, monkeypatch):
    pytest.importorskip("sklearn")
    from sklearn.linear_model import LogisticRegression
    import docify.matching_data as data
    path = corpus(tmp_path)
    raw = json.loads(path.read_text())
    for case in raw["cases"]:
        if case["split"] == "test":
            (path.parent / case["labels"]["path"]).write_text('{"not": "valid row labels"}')
    rewrite(path, raw)
    manifest, _ = load_manifest(path)
    expected_x, expected_y = training_pairs(collect(path.parent, [c for c in manifest.cases if c.split == "train"]))
    seen = []
    original_read, original_fit = data.read_case, LogisticRegression.fit
    def read(root, case):
        seen.append(case.split)
        return original_read(root, case)
    def fit(self, x, y, **kwargs):
        assert x == expected_x and y == expected_y
        return original_fit(self, x, y, **kwargs)
    monkeypatch.setattr(data, "read_case", read)
    monkeypatch.setattr(LogisticRegression, "fit", fit)
    import pymongo
    monkeypatch.setattr(pymongo, "MongoClient", lambda *a, **kw: pytest.fail("Training tried MongoDB"))
    output = tmp_path / "changed-test"
    train_model(path, kind="logistic", output=output)
    original = load_model(trained["logistic"][0]).definition
    new = load_model(output / "model.json").definition
    assert original.parameters == new.parameters and original.policy == new.policy
    assert original.provenance.manifest_sha256 != new.provenance.manifest_sha256
    assert set(seen) == {"train", "development"}


@pytest.mark.parametrize("change, message", [("development-only", "requires train and development"),
    ("one-group", "at least two"), ("no-unmapped", "explicitly unmapped"), ("no-positive", "positive matches"),
    ("missing-field", "every parsed field"), ("missing-row", "every parsed row")])
def test_invalid_training_corpus(tmp_path, change, message):
    path = corpus(tmp_path)
    raw = json.loads(path.read_text())
    if change == "development-only": raw["cases"] = [raw["cases"][2]]
    elif change == "one-group": raw["cases"][1]["source_group"] = raw["cases"][0]["source_group"]
    else:
        for case in raw["cases"]:
            if case["split"] != "train": continue
            label_path = path.parent / case["labels"]["path"]
            labels = json.loads(label_path.read_text())
            if change == "no-unmapped": labels["fields"] = [f for f in labels["fields"] if f["target"] is not None]
            elif change == "no-positive":
                for f in labels["fields"]: f["target"] = None
            elif change == "missing-field": labels["fields"].pop()
            elif change == "missing-row": labels["rows"].pop()
            if change == "no-unmapped":
                # Remove the intentionally ignored source field too, keeping labels complete.
                source_path = path.parent / case["source"]["path"]
                if case["id"] == "orders":
                    import csv, io
                    rows = list(csv.DictReader(source_path.open()))
                    text = io.StringIO(); writer = csv.DictWriter(text, fieldnames=[k for k in rows[0] if k != "internal_note"])
                    writer.writeheader(); writer.writerows([{k:v for k,v in r.items() if k != "internal_note"} for r in rows])
                    source_path.write_text(text.getvalue())
                else:
                    rows = [json.loads(line) for line in source_path.read_text().splitlines()]
                    for row in rows: del row["debug"]
                    source_path.write_text("\n".join(json.dumps(r) for r in rows))
            label_path.write_text(json.dumps(labels))
    rewrite(path, raw)
    output = tmp_path / "invalid-output"
    with pytest.raises(ValueError, match=message): train_model(path, kind="logistic", output=output)
    assert not output.exists()


@pytest.mark.parametrize("split, identity", [("development", "group"), ("development", "bytes"), ("test", "dev-group"), ("test", "dev-bytes")])
def test_cross_manifest_leakage_rejected(trained, tmp_path, split, identity):
    path = corpus(tmp_path)
    raw = json.loads(path.read_text())
    case = raw["cases"][2 if identity.startswith("dev") else 0]
    case["split"] = split
    if "bytes" in identity: case["source_group"] = "renamed-to-hide-original"
    raw["cases"] = [case]
    rewrite(path, raw)
    output = tmp_path / "leaked"
    with pytest.raises(ValueError, match="overlaps"):
        evaluate_model(path, model_path=trained["logistic"][0], split=split, output=output)
    assert not output.exists()


def test_development_identified_as_selection_data(trained, tmp_path):
    result = evaluate_model(MANIFEST, model_path=trained["logistic"][0], split="development", output=tmp_path / "dev")
    assert result["uses_selection_sources"]


def test_review_only_fallback_and_empty_metric_denominators():
    manifest, _ = load_manifest(MANIFEST)
    development = collect(MANIFEST.parent, [c for c in manifest.cases if c.split == "development"])
    # All equal scores imply insufficient margins; no threshold has trusted coverage.
    from docify.matching_model import Parameters
    constant = definition(parameters=Parameters(kind="logistic", coefficients=[0.] * 4, intercept=0.))
    policy, rows, result, _ = choose_policy(constant, development, 1.)
    assert policy.review_only and all(r["predicted_target"] is None and r["review_required"] for r in rows)
    assert result["precision"]["value"] is None
    assert metrics([])["f1"]["value"] is None
    row = deepcopy(rows[0]); row.update(expected_target="correct", predicted_target="wrong", top_candidates=["wrong", "correct"], review_required=False)
    result = metrics([row])
    assert result["precision"]["value"] == result["recall"]["value"] == result["f1"]["value"] == 0
    assert result["high_confidence_precision"]["value"] == 0
    assert result["recall_at_3"]["value"] == 1


def test_collisions_stay_in_conversion_denominator(trained, tmp_path):
    from docify.matching_model import Parameters, Policy
    model = load_model(trained["logistic"][0]).definition
    constant = model.model_copy(update={"parameters": Parameters(kind="logistic", coefficients=[0.] * 4, intercept=4.),
                                     "policy": Policy(threshold=0.)})
    path = tmp_path / "collision.json"; path.write_text(json.dumps(seal(constant)))
    result = evaluate_model(MANIFEST, model_path=path, split="test", output=tmp_path / "out")
    conversion = result["conversion"]["logistic"]
    assert conversion["mapping_review_required_records"] == 9
    assert conversion["conversion_coverage"]["value"] == 0
    assert conversion["row_accuracy"]["value"] is None
    assert conversion["all_record_accuracy"] == {"numerator": 0, "denominator": 9, "value": 0.}
    assert result["conversion"]["oracle"]["row_accuracy"]["value"] == 1


def test_changed_inputs_prevent_publication(tmp_path, monkeypatch):
    pytest.importorskip("sklearn")
    import docify.training as training
    path = corpus(tmp_path)
    original = training.choose_policy
    def changed(*args, **kwargs):
        result = original(*args, **kwargs)
        (path.parent / "smoke/staff.json").write_text("[]")
        return result
    monkeypatch.setattr(training, "choose_policy", changed)
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        train_model(path, kind="logistic", output=tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_cli_roundtrip_and_oracle_failure(trained, tmp_path):
    def cli(*args):
        return subprocess.run([sys.executable, "-m", "docify.cli", *map(str, args)], capture_output=True, text=True)
    output = tmp_path / "cli-fit"
    result = cli("train", "--manifest", MANIFEST, "--model", "logistic", "--output", output)
    assert result.returncode == 0, result.stderr
    result = cli("evaluate-model", "--manifest", MANIFEST, "--model", output / "model.json", "--split", "test", "--output", tmp_path / "cli-eval")
    assert result.returncode == 0, result.stderr
    path = corpus(tmp_path)
    raw = json.loads(path.read_text()); label_path = path.parent / raw["cases"][3]["labels"]["path"]
    labels = json.loads(label_path.read_text()); labels["rows"][0]["document"]["price"] = 999.
    label_path.write_text(json.dumps(labels)); rewrite(path, raw)
    result = cli("evaluate-model", "--manifest", path, "--model", trained["logistic"][0], "--split", "test", "--output", tmp_path / "wrong-labels")
    assert result.returncode == 1 and "oracle conversion differs" in result.stderr
    result = cli("train", "--manifest", MANIFEST, "--model", "logistic", "--seed", "-1", "--output", tmp_path / "invalid")
    assert result.returncode == 2 and not (tmp_path / "invalid").exists()
