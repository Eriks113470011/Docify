from copy import deepcopy

from docify.api import SESSIONS
from test_v03_api import DEST, client, database, next_preview, save_demo
from test_v04_api import compare, import_payload


SCHEMA = {"record_key": "student_id", "fields": [
    {"name": "student_id", "type": "string", "required": True, "nullable": False},
    {"name": "name", "type": "string"}, {"name": "score", "type": "integer", "required": True, "nullable": False, "minimum": 0}]}


def large_preview(client):
    analyzed = client.post("/api/preview-browser-demo")
    assert analyzed.status_code == 200, analyzed.text
    sid = analyzed.json()["session_id"]
    plan = {"schema": SCHEMA, "reviewed": True, "mappings": [{"dataset_id": dataset, "source": field, "target": field, "confirmed": True}
        for dataset in ("source_1", "source_2") for field in ("student_id", "name", "score")]}
    response = client.post(f"/api/sessions/{sid}/preview", json=plan)
    assert response.status_code == 200, response.text
    return sid, response.json(), plan


def records_url(sid, preview): return f"/api/sessions/{sid}/previews/{preview['preview_id']}/records"


def test_browser_searches_after_first_100_and_downloads_complete_matches(client):
    sid, preview, _ = large_preview(client); root = records_url(sid, preview)
    assert preview["summary"]["accepted"] == 150 and len(preview["accepted"]) == 100
    assert preview["summary"]["rejected"] == 4 and preview["summary"]["duplicates"] == 1
    page = client.get(root + "?offset=125&limit=25").json()
    assert len(page["records"]) == 25 and page["records"][0]["document"]["student_id"] == "00125"
    found = client.get(root + "?q=00135").json()
    assert found["matched_count"] == 1 and found["records"][0]["document"]["name"] == "Student 135"
    assert found["import_accepted_count"] == 150
    assert client.get(root + "?q=%5EStudent").json()["matched_count"] == 0
    download = client.get(root + "?q=Student&download=true&limit=25")
    assert "attachment" in download.headers["content-disposition"]
    assert len(download.json()["records"]) == download.json()["matched_count"] == 145
    assert len(client.get(f"/api/sessions/{sid}/export/{preview['preview_id']}/documents").json()) == 150


def test_source_rejection_field_and_code_filters_and_diagnostics(client):
    sid, preview, _ = large_preview(client); root = records_url(sid, preview)
    page = client.get(root + "?source_id=source_2").json()
    assert page["matched_count"] == 5
    assert {s["id"]: s["count"] for s in page["facets"]["sources"]} == {"source_1": 145, "source_2": 5}
    rejected = client.get(root + "?kind=rejected&error_field=score&error_code=required").json()
    assert rejected["matched_count"] == 1 and rejected["records"][0]["original"]["student_id"] == "00992"
    assert rejected["category_total"] == 4 and rejected["import_accepted_count"] == 150
    duplicate = client.get(root + "?kind=duplicates").json()
    assert duplicate["matched_count"] == 1 and duplicate["records"][0]["key"] == "00000"
    assert client.get(root + "?kind=unmatched").json()["category_total"] == 0


def test_merge_unmatched_and_assembly_rejections_are_available(client):
    pipeline = save_demo(client); sid, preview = next_preview(client, pipeline)
    page = client.get(records_url(sid, preview) + "?kind=unmatched").json()
    assert page["matched_count"] == preview["summary"]["unmatched"] == 1
    assert page["records"][0]["reason"]
    plan = client.get(f"/api/sessions/{sid}/export/{preview['preview_id']}/merge_plan").json()
    relation = next(r for r in plan["relationships"] if r["cardinality"] == "one")
    source = next(s for s in plan["sources"] if s["dataset_id"] == relation["dataset_id"])
    foreign = next(m for m in source["mappings"] if m["target"] == relation["foreign_key"])
    strings = {f["name"] for f in source["schema"]["fields"] if f["type"] == "string"}
    # A deliberately wrong reviewed join maps a different string column to the
    # foreign key, leaving required related objects absent for these students.
    other = next(m for m in source["mappings"] if m["target"] in strings and m["target"] != relation["foreign_key"])
    foreign["target"] = None; other["target"] = relation["foreign_key"]; relation["required"] = True
    changed = client.post(f"/api/sessions/{sid}/merge-preview", json=plan)
    assert changed.status_code == 200, changed.text
    rejected = client.get(records_url(sid, changed.json()) + "?kind=rejected&error_code=required_relationship").json()
    assert rejected["matched_count"] == 3 and all(item["stage"] == "assembly" for item in rejected["records"])
    assert all(item["document"] and item["original"]["records"] for item in rejected["records"])


def test_browsing_never_contacts_mongodb_or_mutates_saved_preview(client, monkeypatch):
    sid, preview, _ = large_preview(client)
    native = SESSIONS[sid]["previews"][preview["preview_id"]]; before = deepcopy(native)
    def forbidden(*args, **kwargs): raise AssertionError("Browsing a stored preview must not contact MongoDB")
    monkeypatch.setattr("pymongo.MongoClient", forbidden)
    root = records_url(sid, preview)
    for suffix in ("?q=00135", "?kind=rejected&error_code=conversion", "?kind=duplicates", "?download=true"):
        assert client.get(root + suffix).status_code == 200
    assert native == before and not SESSIONS[sid]["comparisons"]


def test_filtered_view_leaves_database_comparison_and_full_import_scope_intact(client, database):
    sid, preview, _ = large_preview(client); root = records_url(sid, preview)
    review = compare(client, sid, preview)
    before = deepcopy(SESSIONS[sid]["previews"][preview["preview_id"]]["accepted"])
    assert client.get(root + "?q=00135").json()["matched_count"] == 1
    assert SESSIONS[sid]["comparisons"][review["comparison_id"]]["report"]["summary"]["new"] == 150
    outcome = client.post(f"/api/sessions/{sid}/import", json={**import_payload(preview, review), "batch_size": 500})
    assert outcome.status_code == 200, outcome.text
    assert outcome.json()["inserted"] == outcome.json()["attempted"] == 150
    assert SESSIONS[sid]["previews"][preview["preview_id"]]["accepted"] == before
    assert len(database[(DEST["database"], DEST["collection"])].documents) == 150


def test_view_filters_cannot_hide_a_blocking_destination_rule(client, database):
    from comparison_support import ReviewCollection
    sid, preview, _ = large_preview(client)
    collection = database[(DEST["database"], DEST["collection"])]=ReviewCollection([], exists=True)
    collection.validator={"$jsonSchema":{"properties":{"score":{"minimum":25}}}}
    assert client.get(records_url(sid, preview) + "?q=00135").json()["matched_count"] == 1
    review = compare(client, sid, preview)
    assert review["destination_validation"]["status"] == "blocked" and review["destination_validation"]["failed"] == 150
    response = client.post(f"/api/sessions/{sid}/import", json={**import_payload(preview, review), "confirm_unchecked_validation": True})
    assert response.status_code == 409 and not collection.writes and not collection.indexes


def test_stale_preview_and_invalid_queries_fail_without_using_another_preview(client):
    sid, preview, plan = large_preview(client); root = records_url(sid, preview)
    for query in ("?kind=validator", "?limit=101", "?offset=-1", "?q=" + "x" * 101):
        assert client.get(root + query).status_code == 422
    assert client.get(root + "?error_field=score").status_code == 400
    beyond = client.get(root + "?offset=99999").json()
    assert beyond["offset"] == 125 and beyond["records"]
    newer = client.post(f"/api/sessions/{sid}/preview", json=plan)
    assert newer.status_code == 200
    assert client.get(root).status_code == 404
    assert client.get(records_url(sid, newer.json())).status_code == 200
    client.delete(f"/api/sessions/{sid}")
    assert client.get(records_url(sid, newer.json())).status_code == 404
