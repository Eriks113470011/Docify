import json

from docify import history
from docify.api import SESSIONS
from comparison_support import ReviewCollection
from test_unique_check import unique
from test_v03_api import DEST, client, database
from test_v04_api import compare, import_payload


def flat_preview(client, rows):
    schema = {"record_key": "student_id", "fields": [{"name": "student_id", "type": "string", "required": True, "nullable": False}, {"name": "email", "type": "string"}]}
    analysis = client.post("/api/analyze", files=[("files", ("students.csv", rows.encode()))], data={"target_schema": json.dumps(schema)}).json()
    sid = analysis["session_id"]
    plan = {"schema": schema, "reviewed": True, "mappings": [{"dataset_id": "source_1", "source": name, "target": name, "confirmed": True} for name in ("student_id", "email")]}
    response = client.post(f"/api/sessions/{sid}/preview", json=plan)
    assert response.status_code == 200, response.text
    return sid, response.json()


def destination(database, **index_options):
    collection = ReviewCollection([])
    collection.index_specs.append(unique(**index_options))
    database[(DEST["database"], DEST["collection"])] = collection
    return collection


def test_unique_conflict_blocks_flat_import_and_is_saved_without_business_documents(client, database):
    collection = destination(database)
    sid, preview = flat_preview(client, "student_id,email\n00101,same@example.com\n00102,same@example.com\n")
    review = compare(client, sid, preview); check = review["unique_validation"]
    assert check["status"] == "blocked" and check["issue_count"] == 2
    assert review["destination_validation"]["status"] == "no_validator"
    assert not history._path().exists()
    export = client.get(f"/api/sessions/{sid}/export/{preview['preview_id']}/unique_validation")
    assert export.status_code == 200 and export.json()["issues"][0]["source"]["file_name"] == "students.csv"
    assert "attachment" in export.headers["content-disposition"]
    payload = {**import_payload(preview, review), "confirm_unchecked_indexes": True, "confirm_unchecked_validation": True}
    blocked = client.post(f"/api/sessions/{sid}/import", json=payload)
    assert blocked.status_code == 409 and "No document writes" in blocked.text
    run = client.get("/api/imports").json()["imports"][0]
    assert run["status"] == "blocked" and run["unique_validation"]["conflicts"] == 2
    assert "issues" not in run["unique_validation"] and not run["unchecked_indexes_confirmed"]
    assert not collection.writes and not collection.indexes
    fixed_sid, fixed = flat_preview(client, "student_id,email\n00101,ana@example.com\n00102,sam@example.com\n")
    fixed_review = compare(client, fixed_sid, fixed)
    assert fixed_review["unique_validation"]["status"] == "passed"
    result = client.post(f"/api/sessions/{fixed_sid}/import", json=import_payload(fixed, fixed_review))
    assert result.status_code == 200 and result.json()["inserted"] == 2
    run = client.get(f"/api/imports/{result.json()['run_id']}").json()
    assert run["unique_validation"]["status"] == "passed" and not run["unchecked_indexes_confirmed"]


def test_partial_index_acknowledgement_is_independent_and_recorded(client, database):
    collection = destination(database, partialFilterExpression={"email": {"$exists": True}})
    sid, preview = flat_preview(client, "student_id,email\n00101,ana@example.com\n")
    review = compare(client, sid, preview)
    assert review["unique_validation"]["status"] == "unavailable"
    payload = {**import_payload(preview, review), "confirm_unchecked_validation": True}
    assert client.post(f"/api/sessions/{sid}/import", json=payload).status_code == 409
    assert not collection.writes and not collection.indexes
    review = compare(client, sid, preview)
    payload = {**import_payload(preview, review), "confirm_unchecked_indexes": True}
    result = client.post(f"/api/sessions/{sid}/import", json=payload)
    assert result.status_code == 200, result.text
    run = client.get(f"/api/imports/{result.json()['run_id']}").json()
    assert run["unchecked_indexes_confirmed"] and not run["unchecked_validation_confirmed"]


def test_index_change_and_missing_native_review_block_api_import(client, database):
    collection = destination(database)
    sid, preview = flat_preview(client, "student_id,email\n00101,ana@example.com\n")
    review = compare(client, sid, preview)
    collection.index_specs.append(unique("new_index", key={"other": 1}))
    response = client.post(f"/api/sessions/{sid}/import", json=import_payload(preview, review))
    assert response.status_code == 409 and "index definitions" in response.text
    assert not collection.writes and not collection.indexes
    review = compare(client, sid, preview)
    SESSIONS[sid]["comparisons"][review["comparison_id"]].pop("unique_check")
    response = client.post(f"/api/sessions/{sid}/import", json=import_payload(preview, review))
    assert response.status_code == 409 and "review is missing" in response.text


def test_unique_export_sampling_preserves_full_download_and_failed_comparison_clears_export(client, database):
    collection = destination(database)
    sid, preview = flat_preview(client, "student_id,email\n" + "".join(f"{i:05d},same@example.com\n" for i in range(101)))
    check = compare(client, sid, preview)["unique_validation"]
    assert check["issue_count"] == 101 and len(check["issues"]) == 100
    root = f"/api/sessions/{sid}/export/{preview['preview_id']}"
    assert len(client.get(root + "/unique_validation").json()["issues"]) == 101
    audit = client.get(root + "/audit").json()
    assert len(audit["database_review"]["unique_validation"]["issues"]) == 101
    assert "unique_check" not in audit and "metadata" not in audit["database_review"]["unique_validation"]
    collection.documents = [{"student_id": "00000"}, {"student_id": "00000"}]
    response = client.post(f"/api/sessions/{sid}/compare", json={"preview_id": preview["preview_id"], "destination": DEST})
    assert response.status_code == 400 and not SESSIONS[sid]["comparisons"]
    assert client.get(root + "/unique_validation").status_code == 404
    assert not collection.writes
