import json
import sqlite3
from pathlib import Path

import pytest

from docify.merge import build_merge_preview
from docify.models import MergePlan
from docify.parsers import parse_file
from docify.pipeline_models import ApplyPipelineRequest
from docify.pipelines import PipelineConflict, bind_pipeline, get_pipeline, list_pipelines, match_roles, save_pipeline
from test_merge import merge_data

NEXT = Path(__file__).resolve().parents[1] / "docify/static/pipeline_demo"


@pytest.fixture
def saved_pipeline(tmp_path, monkeypatch):
    monkeypatch.setenv("DOCIFY_STATE_DIR", str(tmp_path))
    datasets, plan = merge_data()
    pipeline = save_pipeline(build_merge_preview(datasets, plan), datasets, "Student Enrollment Import",
                             {"database":"docify_demo", "collection":"students_v03"})
    return pipeline


def next_data(drift=False):
    names = ["course_enrollments_october.xlsx", "students_drift.csv" if drift else "students_october.csv", "home_addresses_october.json"]
    return [parse_file(name, (NEXT/name).read_bytes(), f"source_{i}") for i, name in enumerate(names, 1)]


def bind_request(pipeline, datasets, **kwargs):
    return ApplyPipelineRequest(expected_version=pipeline.version,
        bindings={m["role_id"]:m["dataset_id"] for m in match_roles(pipeline,datasets)}, confirmed_bindings=True,
        acknowledged_drift=True, **kwargs)


def test_persisted_pipeline_contains_no_rows_credentials_or_conflict_choices(saved_pipeline, tmp_path):
    with sqlite3.connect(tmp_path/"pipelines.sqlite3") as db:
        text=db.execute("SELECT document FROM pipeline_versions WHERE pipeline_id=?",(saved_pipeline.id,)).fetchone()[0]
    assert "ana@example.test" not in text
    assert "12 Maple Lane" not in text
    assert "mongodb://" not in text
    assert "mongodb+srv://" not in text
    assert "samples" not in text
    loaded=get_pipeline(saved_pipeline.id)
    assert loaded.name == "Student Enrollment Import"
    assert loaded.plan.resolutions == []
    assert loaded.plan.main_dataset_id == "role_1"
    assert loaded.plan.reviewed is False
    assert list_pipelines()[0]["id"] == loaded.id


def test_reordered_and_renamed_files_match_saved_roles(saved_pipeline):
    datasets=next_data()
    matches=match_roles(saved_pipeline,datasets)
    assert {m["role_id"]:m["dataset_id"] for m in matches} == {"role_1":"source_2", "role_2":"source_3", "role_3":"source_1"}
    result=bind_pipeline(saved_pipeline,datasets,bind_request(saved_pipeline,datasets))
    assert result["drift"] == []
    result["merge_plan"]["reviewed"]=True
    preview=build_merge_preview(datasets,MergePlan.model_validate(result["merge_plan"]))
    assert preview["summary"]["accepted"] == 3
    assert preview["summary"]["attached_records"] == 7
    assert preview["summary"]["unmatched"] == 1


def test_missing_required_column_requires_explicit_replacement(saved_pipeline):
    datasets=next_data(drift=True)
    request=bind_request(saved_pipeline,datasets)
    inspection=bind_pipeline(saved_pipeline,datasets,request,require_ack=False)
    assert any(d["field"]=="Student ID" and d["blocking"] for d in inspection["drift"])
    with pytest.raises(ValueError, match="Required"):
        bind_pipeline(saved_pipeline,datasets,request)
    request.column_replacements={"role_1":{"Student ID":"Student No","Email":"Email Address"}}
    result=bind_pipeline(saved_pipeline,datasets,request)
    assert {d["code"] for d in result["drift"]} >= {"renamed_column","added_column","changed_types"}
    assert not any(d["blocking"] for d in result["drift"])
    result["merge_plan"]["reviewed"]=True
    preview=build_merge_preview(datasets,MergePlan.model_validate(result["merge_plan"]))
    assert {e["document"]["student_id"] for e in preview["accepted"]} == {"00101","00103"}
    assert any(e["errors"][0]["field"]=="gpa" for e in preview["rejected"])


def test_bindings_and_drift_require_confirmation(saved_pipeline):
    datasets=next_data()
    request=bind_request(saved_pipeline,datasets)
    request.confirmed_bindings=False
    with pytest.raises(ValueError, match="Confirm"):
        bind_pipeline(saved_pipeline,datasets,request)
    datasets=next_data(True)
    request=bind_request(saved_pipeline,datasets,column_replacements={"role_1":{"Student ID":"Student No","Email":"Email Address"}})
    request.acknowledged_drift=False
    with pytest.raises(ValueError, match="acknowledge"):
        bind_pipeline(saved_pipeline,datasets,request)


def test_new_upload_requires_explicit_ignore(saved_pipeline):
    datasets=next_data()+[parse_file("notes.csv",b"id,note\nother,ignore", "source_4")]
    request=bind_request(saved_pipeline,datasets)
    with pytest.raises(ValueError, match="ignore"):
        bind_pipeline(saved_pipeline,datasets,request)
    request.ignored_datasets=["source_4"]
    assert bind_pipeline(saved_pipeline,datasets,request)["merge_plan"]["ignored_datasets"] == ["source_4"]


def test_ambiguous_matches_are_flagged(saved_pipeline):
    datasets=next_data()
    extra=parse_file("another_students.csv",(NEXT/"students_october.csv").read_bytes(),"source_4")
    matches=match_roles(saved_pipeline,datasets+[extra])
    assert next(m for m in matches if m["role_id"]=="role_1")["needs_review"]


def test_pipeline_version_guards_survive_reloading(saved_pipeline):
    datasets,plan=merge_data()
    preview=build_merge_preview(datasets,plan)
    updated=save_pipeline(preview,datasets,"Revised",saved_pipeline.destination.model_dump(),saved_pipeline.id,1)
    assert get_pipeline(saved_pipeline.id).version == 2
    with pytest.raises(PipelineConflict):
        save_pipeline(preview,datasets,"Stale",saved_pipeline.destination.model_dump(),saved_pipeline.id,1)
    with pytest.raises(PipelineConflict):
        bind_pipeline(updated,next_data(),bind_request(saved_pipeline,next_data()))


@pytest.mark.parametrize("value",["../escape","x"*32,"/tmp/pipeline",""])
def test_pipeline_ids_cannot_escape_storage(value):
    with pytest.raises(ValueError,match="identifier"):
        get_pipeline(value)


def test_duplicate_bindings_and_invalid_column_replacements_are_rejected(saved_pipeline):
    datasets=next_data()
    request=bind_request(saved_pipeline,datasets)
    request.bindings["role_2"]=request.bindings["role_1"]
    with pytest.raises(ValueError,match="only one"):
        bind_pipeline(saved_pipeline,datasets,request)
    request=bind_request(saved_pipeline,datasets,column_replacements={"role_1":{"Email":"not_present"}})
    with pytest.raises(ValueError,match="replacements"):
        bind_pipeline(saved_pipeline,datasets,request)
