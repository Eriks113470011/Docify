"""Shared merge fixture required by the checked-in v0.3 regression tests."""
from pathlib import Path

from docify.inference import infer_schema, profile_dataset, suggest_mappings
from docify.merge import build_merge_preview
from docify.models import MergePlan
from docify.parsers import parse_file


def merge_data():
    root=Path(__file__).resolve().parents[1]/"docify/static/merge_demo"
    names=["students.csv","addresses.json","enrollments.xlsx"]
    datasets=[parse_file(name,(root/name).read_bytes(),f"source_{i}") for i,name in enumerate(names,1)]
    sources=[]
    for dataset in datasets:
        profile=profile_dataset(dataset)
        schema=infer_schema([profile])
        for field in schema.fields:
            if field.name=="student_id":field.required,field.nullable=True,False
        schema.record_key="student_id"
        mappings=[{key:m[key] for key in ("dataset_id","source","target")} | {"confirmed":bool(m["target"])}
                  for m in suggest_mappings([profile],schema)]
        sources.append({"dataset_id":dataset.id,"schema":schema.model_dump(),"mappings":mappings})
    return datasets,MergePlan.model_validate({"main_dataset_id":"source_1","sources":sources,"reviewed":True,
        "relationships":[{"dataset_id":"source_2","foreign_key":"student_id","target":"address","cardinality":"one"},
                         {"dataset_id":"source_3","foreign_key":"student_id","target":"enrollments","cardinality":"many","child_key":"enrollment_id"}]})


def test_merge_fixture_has_two_students_and_one_orphan():
    preview=build_merge_preview(*merge_data())
    assert preview["summary"]["accepted"]==2
    assert preview["summary"]["attached_records"]==5
    assert preview["summary"]["unmatched"]==1
