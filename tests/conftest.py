from pathlib import Path

import pytest

from docify.inference import profile_dataset, suggest_mappings
from docify.models import ReviewPlan, TargetSchema
from docify.parsers import parse_file

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def isolated_state(tmp_path,monkeypatch):
    monkeypatch.setenv("DOCIFY_STATE_DIR",str(tmp_path/"state"))
    from docify.mongo_clients import close_clients
    close_clients()
    # Historical fixtures use example routes explicitly. Normal startup does not.
    monkeypatch.setenv("DOCIFY_ENABLE_DEMOS", "1")
    yield
    close_clients()


@pytest.fixture
def demo_data():
    datasets = [parse_file(name, (ROOT / "examples" / name).read_bytes(), f"source_{i}")
                for i, name in enumerate(["students.csv", "enrollment.json", "updates.xlsx"], 1)]
    schema = TargetSchema.model_validate_json((ROOT / "examples" / "student-schema.json").read_text())
    suggestions = suggest_mappings([profile_dataset(d) for d in datasets], schema)
    plan = ReviewPlan.model_validate({"schema": schema.model_dump(), "reviewed": True,
                                     "mappings": [{"dataset_id": m["dataset_id"], "source": m["source"], "target": m["target"], "confirmed": True} for m in suggestions]})
    return datasets, plan
