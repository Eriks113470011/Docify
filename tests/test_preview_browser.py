from copy import deepcopy
from datetime import datetime, timezone

import pytest

from docify.preview_browser import browse_preview


def entry(key, source="source_1", **values):
    return {"document": {"student_id": key, **values}, "original": {},
            "source": {"dataset_id": source, "file_name": source + ".csv", "location": "row " + key}}


def test_pagination_reaches_every_record_beyond_first_100_in_stable_order():
    preview = {"accepted": [entry(f"{i:05d}") for i in range(137)]}
    keys = []
    offset = 0
    while True:
        page = browse_preview(preview, offset=offset, limit=25)
        keys.extend(item["document"]["student_id"] for item in page["records"])
        assert page["category_total"] == page["matched_count"] == 137
        if page["next_offset"] is None: break
        offset = page["next_offset"]
    assert keys == [f"{i:05d}" for i in range(137)]
    assert page["offset"] == 125 and page["previous_offset"] == 100
    beyond = browse_preview(preview, offset=999, limit=25)
    assert beyond["offset"] == 125 and beyond["requested_offset"] == 999


def test_literal_search_handles_unicode_dates_nested_original_values_and_long_text():
    preview = {"accepted": [entry("00103", name="ÅSA", nested={"code": "CS.101[2]"}, active=True,
        joined=datetime(2026, 10, 15, tzinfo=timezone.utc), description="x" * 20_000 + "TAILMARKER")]}
    preview["accepted"][0]["original"] = {"original_identifier": "000777"}
    for query in ("åsa", "cs.101[2]", "true", "2026-10-15", "tailmarker", "000777", "00103", "source_1.csv"):
        assert browse_preview(preview, query=query)["matched_count"] == 1
    assert browse_preview(preview, query="^ÅSA$")["matched_count"] == 0


def test_primary_source_filter_and_category_facets_are_entry_counts():
    preview = {"accepted": [entry("1"), entry("2", "source_2")]}
    preview["accepted"][0]["original"] = {"records": [{"source": {"dataset_id": "source_2"}, "original": {"name": "child"}}]}
    page = browse_preview(preview, source_id="source_2")
    assert [e["document"]["student_id"] for e in page["records"]] == ["2"]
    assert [s["count"] for s in page["facets"]["sources"]] == [1, 1]
    assert browse_preview(preview, query="child")["matched_count"] == 1


def test_error_field_and_code_must_describe_the_same_error():
    rejected = entry("1"); rejected["errors"] = [{"field": "gpa", "code": "conversion", "message": "Wrong type"},
        {"field": "email", "code": "required", "message": "Missing"}, {"field": "gpa", "code": "conversion", "message": "Another issue"}]
    preview = {"accepted": [], "rejected": [rejected]}
    assert browse_preview(preview, kind="rejected", error_field="gpa", error_code="required")["matched_count"] == 0
    page = browse_preview(preview, kind="rejected", error_field="gpa", error_code="conversion")
    assert page["matched_count"] == 1
    assert page["facets"]["error_fields"] == [{"value": "email", "count": 1}, {"value": "gpa", "count": 1}]
    assert page["facets"]["error_codes"] == [{"value": "conversion", "count": 1}, {"value": "required", "count": 1}]


def test_filtered_download_has_all_matches_and_never_changes_the_preview():
    preview = {"accepted": [entry(f"{i:05d}", name="Student") for i in range(150)], "summary": {"accepted": 150}}
    before = deepcopy(preview)
    page = browse_preview(preview, query="Student", limit=25)
    download = browse_preview(preview, query="Student", limit=25, offset=100, download=True)
    assert len(page["records"]) == 25 and len(download["records"]) == 150
    assert download["limit"] is None and download["offset"] == 0 and download["next_offset"] is None
    assert page["import_accepted_count"] == download["import_accepted_count"] == 150
    assert preview == before


@pytest.mark.parametrize("kind", ["accepted", "rejected", "duplicates", "unmatched"])
def test_empty_categories_are_explicit(kind):
    page = browse_preview({"accepted": []}, kind=kind, query="missing")
    assert page["records"] == [] and page["matched_count"] == page["offset"] == 0
    assert page["previous_offset"] is None and page["next_offset"] is None


@pytest.mark.parametrize("kwargs", [{"kind": "validator"}, {"limit": 0}, {"limit": 101}, {"offset": -1},
    {"offset": 100_001}, {"query": "x" * 101}, {"source_id": "x" * 65}, {"error_field": "x" * 257},
    {"error_code": "x" * 65}, {"error_field": "gpa"}])
def test_invalid_queries_do_not_modify_preview(kwargs):
    preview = {"accepted": [entry("1")]}; before = deepcopy(preview)
    with pytest.raises(ValueError): browse_preview(preview, **kwargs)
    assert preview == before
