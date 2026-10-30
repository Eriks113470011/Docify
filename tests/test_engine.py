from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from docify.engine import build_preview, convert, extended, validator_for
from docify.inference import infer_schema, profile_dataset, suggest_mappings
from docify.models import FieldSpec, TargetSchema
from docify.parsers import parse_file


def test_student_workflow_ground_truth(demo_data):
    datasets, plan = demo_data
    preview = build_preview(datasets, plan)
    assert preview["summary"] == {"total": 12, "accepted": 5, "rejected": 5, "duplicates": 2}
    assert {row["document"]["student_id"] for row in preview["accepted"]} == {"00101", "00102", "00103", "00105", "00107"}
    first = preview["accepted"][0]
    assert first["document"]["postal_code"] == "00501"
    assert first["document"]["active"] is True
    assert first["document"]["gpa"] == 3.8
    assert first["original"]["Student ID"] == "00101"
    assert any(e["code"] == "duplicate_conflict" for row in preview["rejected"] for e in row["errors"])
    assert len(first["transformations"]) == 7


def test_mapping_review_and_collisions_block_preview(demo_data):
    datasets, plan = demo_data
    plan.reviewed = False
    with pytest.raises(ValueError, match="Review"):
        build_preview(datasets, plan)
    plan.reviewed = True
    plan.mappings[0].confirmed = False
    with pytest.raises(ValueError, match="Confirm"):
        build_preview(datasets, plan)
    plan.mappings[0].confirmed = True
    plan.mappings[1].target = plan.mappings[0].target
    with pytest.raises(ValueError, match="Multiple"):
        build_preview(datasets, plan)


def test_plan_requires_explicit_skips_and_known_fields(demo_data):
    datasets, plan = demo_data
    plan.mappings.pop()
    with pytest.raises(ValueError, match="exactly one"):
        build_preview(datasets, plan)


@pytest.mark.parametrize("value,kind", [("0012", "integer"), ("0012", "number"), (True, "integer"),
                                      (True, "number"), ("1.5", "integer"), ("maybe", "boolean"),
                                      ("NaN", "number"), (str(2**63), "integer"), (2**53+1, "number"),
                                      ("9007199254740993", "number"), ("0.1234567890123456789", "number"),
                                      ({"x": 1}, "string"), ("03/04/2026", "date"), ("2026-02-30", "date")])
def test_conservative_conversions(value, kind):
    with pytest.raises((ValueError, TypeError)):
        convert(value, FieldSpec(name="value", type=kind))


def test_explicit_date_order_utc_and_extended_json():
    field = FieldSpec(name="date", type="date", date_format="dmy")
    result = convert("03/04/2026", field)
    assert result == datetime(2026, 4, 3, tzinfo=timezone.utc)
    assert extended(result) == {"$date": "2026-04-03T00:00:00.000Z"}
    assert convert("2026-04-03T01:00:00+01:00", field) == result


def test_schema_inference_preserves_id_and_flags_dates():
    data = parse_file("x.csv", b"studentId,dob,Is Active\n001,03/04/2026,Yes\n002,04/05/2026,No")
    profile = profile_dataset(data)
    schema = infer_schema([profile])
    assert schema.record_key == "student_id"
    assert schema.fields[0].type == "string"
    assert schema.fields[1].type == "string"
    suggestions = suggest_mappings([profile], schema)
    assert suggestions[0]["review_required"]  # leading zeros require review
    assert profile["fields"][1]["warnings"]


def test_unknown_field_low_score_and_alias_matching():
    data = parse_file("x.csv", b"student_number,unrelated_xyz\n0001,abc")
    schema = TargetSchema(fields=[FieldSpec(name="student_id", type="string")])
    suggestions = suggest_mappings([profile_dataset(data)], schema)
    assert suggestions[0]["target"] == "student_id"
    assert suggestions[1]["target"] is None


def test_unique_record_key_is_required_and_nonnullable():
    with pytest.raises(ValidationError):
        TargetSchema(fields=[FieldSpec(name="id")], record_key="id")


def test_validator_matches_integer_nullable_and_range():
    schema = TargetSchema(fields=[FieldSpec(name="age", type="integer", required=True, nullable=False, minimum=0)])
    rule = validator_for(schema)["$jsonSchema"]
    assert rule["required"] == ["age"]
    assert rule["properties"]["age"]["bsonType"] == ["int", "long"]
    assert rule["properties"]["age"]["minimum"] == 0


def test_optional_missing_fields_omitted_and_strict_unmapped(demo_data):
    datasets, plan = demo_data
    optional = next(m for m in plan.mappings if m.source == "Email Address")
    optional.target = None
    result = build_preview(datasets, plan)
    assert "email" not in result["accepted"][0]["document"]
    plan.schema_.reject_unmapped = True
    result = build_preview(datasets, plan)
    assert any(e["code"] == "unmapped" for r in result["rejected"] for e in r["errors"])
