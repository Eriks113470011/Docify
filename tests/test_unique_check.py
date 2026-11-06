from copy import deepcopy

from bson import ObjectId
import pytest
from pymongo.errors import OperationFailure, ServerSelectionTimeoutError

from docify.comparison import ComparisonStale, compare_preview
from docify.engine import mongo_document
from docify.mongo import import_comparison
from docify.preflight import attach_preflight
from docify.unique_check import attach_unique_check
from comparison_support import ReviewCollection


def preview(*documents):
    return {"schema": {"record_key": "student_id", "fields": []},
            "validator": {"$jsonSchema": {"bsonType": "object"}}, "summary": {"accepted": len(documents)},
            "accepted": [{"document": deepcopy(d), "source": {"dataset_id": "source_1", "file_name": "students.csv", "location": f"row {i+2}"},
                          "original": deepcopy(d), "transformations": []} for i, d in enumerate(documents)]}


def collection(*documents, indexes=()):
    result = ReviewCollection(documents)
    result.index_specs.extend(deepcopy(indexes))
    return result


def unique(name="email_unique", **options):
    return {"name": name, "key": {"email": 1}, "unique": True, **options}


def checked(plan, destination):
    result = compare_preview(plan, destination)
    attach_preflight(plan, destination, result)
    attach_unique_check(plan, destination, result)
    return result


def assert_no_writes(destination):
    assert not destination.writes and not destination.indexes and not destination.creates


def test_incoming_duplicates_have_source_rows_and_cannot_be_overridden():
    plan = preview({"student_id": "00101", "email": "same@example.com"}, {"student_id": "00102", "email": "same@example.com"})
    destination = collection(indexes=[unique()]); review = checked(plan, destination)
    report = review["report"]["unique_validation"]
    assert report["status"] == "blocked" and report["conflicts"] == 2
    assert {i["source"]["location"] for i in report["issues"]} == {"row 2", "row 3"}
    assert {i["kind"] for i in report["issues"]} == {"incoming_duplicate"}
    with pytest.raises(ComparisonStale, match="Unique-index conflicts"):
        import_comparison(plan, destination, review, allow_unchecked_indexes=True, allow_unchecked_validation=True)
    assert_no_writes(destination)


def test_duplicate_against_destination_outside_upload_does_not_export_its_data():
    destination = collection({"student_id": "outside-secret", "email": "taken@example.com", "private_note": "private"}, indexes=[unique()])
    plan = preview({"student_id": "00101", "email": "taken@example.com"})
    report = checked(plan, destination)["report"]["unique_validation"]
    assert report["status"] == "blocked" and report["issues"][0]["kind"] == "existing_value"
    assert "outside-secret" not in str(report) and "private_note" not in str(report) and "taken@example.com" not in str(report)
    assert_no_writes(destination)


def test_update_can_keep_its_own_unique_value_and_reuses_named_record_index():
    destination = collection({"student_id": "00101", "email": "same@example.com", "score": 1}, indexes=[unique()])
    destination.index_specs[1]["name"] = "owner_chosen_name"
    plan = preview({"student_id": "00101", "email": "same@example.com", "score": 2})
    review = checked(plan, destination)
    assert review["report"]["unique_validation"]["status"] == "passed"
    result = import_comparison(plan, destination, review)
    assert result["modified"] == 1 and not destination.indexes


@pytest.mark.parametrize("values,blocked", [((None, None), True), ((None, "different"), False), ((1, 1.0), True), (("1", 1), False), ((True, 1), False)])
def test_single_scalar_key_equality_is_delegated_to_mongodb(values, blocked):
    plan = preview(*[{"student_id": str(i), "email": value} for i, value in enumerate(values)])
    report = checked(plan, collection(indexes=[unique()]))["report"]["unique_validation"]
    assert (report["status"] == "blocked") is blocked


@pytest.mark.parametrize("sparse,explicit_null,blocked", [(False, False, True), (True, False, False), (True, True, True)])
def test_missing_null_and_sparse_membership(sparse, explicit_null, blocked):
    docs = [{"student_id": "1"}, {"student_id": "2"}]
    if explicit_null:
        for d in docs: d["email"] = None
    report = checked(preview(*docs), collection(indexes=[unique(sparse=sparse)]))["report"]["unique_validation"]
    assert (report["status"] == "blocked") is blocked


def test_sparse_null_does_not_conflict_with_existing_missing_field():
    destination = collection({"student_id": "outside"}, indexes=[unique(sparse=True)])
    report = checked(preview({"student_id": "1", "email": None}), destination)["report"]["unique_validation"]
    assert report["status"] == "passed"


def test_compound_unique_values_and_sparse_any_field_rule():
    index = unique(key={"email": 1, "campus": -1}, sparse=True)
    destination = collection({"student_id": "outside", "email": "a", "campus": "north"}, indexes=[index])
    good = preview({"student_id": "1", "email": "a", "campus": "south"}, {"student_id": "2"}, {"student_id": "3"})
    assert checked(good, destination)["report"]["unique_validation"]["status"] == "passed"
    bad = preview({"student_id": "1", "email": "a"}, {"student_id": "2", "email": "a", "campus": None})
    assert checked(bad, destination)["report"]["unique_validation"]["conflicts"] == 2


def test_existing_array_element_hit_is_conservatively_blocked():
    destination = collection({"student_id": "outside", "email": ["a", "b"]}, indexes=[unique()])
    assert checked(preview({"student_id": "1", "email": "a"}), destination)["report"]["unique_validation"]["status"] == "blocked"


def test_releasing_another_records_value_in_same_batch_is_blocked():
    destination = collection({"student_id": "1", "email": "a"}, {"student_id": "2", "email": "b"}, indexes=[unique()])
    report = checked(preview({"student_id": "1", "email": "b"}, {"student_id": "2", "email": "a"}), destination)["report"]["unique_validation"]
    assert report["status"] == "blocked" and report["conflicts"] == 2
    assert all("separate import" in i["message"] for i in report["issues"])


@pytest.mark.parametrize("index,value", [(unique(partialFilterExpression={"active": True}), "a"),
    (unique(collation={"locale": "en", "strength": 2}), "a"), (unique(key={"contact.email": 1}), "a"),
    (unique(), ["a"]), (unique(), {"value": "a"})])
def test_unsupported_semantics_are_explicitly_unavailable(index, value):
    destination = collection(indexes=[index]); plan = preview({"student_id": "1", "email": value})
    review = checked(plan, destination); report = review["report"]["unique_validation"]
    assert report["status"] == "unavailable" and report["requires_unchecked_confirmation"]
    assert report["unchecked_indexes"]
    with pytest.raises(ComparisonStale, match="explicitly acknowledge"):
        import_comparison(plan, destination, review, allow_unchecked_validation=True)
    assert_no_writes(destination)
    assert import_comparison(plan, destination, review, allow_unchecked_indexes=True)["inserted"] == 1


def test_known_conflict_is_not_hidden_by_an_unsupported_index():
    destination = collection(indexes=[unique(), unique("partial", partialFilterExpression={"active": True})])
    plan = preview({"student_id": "1", "email": "a"}, {"student_id": "2", "email": "a"})
    report = checked(plan, destination)["report"]["unique_validation"]
    assert report["status"] == "blocked" and report["unchecked_indexes"] and not report["requires_unchecked_confirmation"]


@pytest.mark.parametrize("missing", [False, True])
def test_proposed_record_key_index_checks_unrelated_existing_duplicates(missing):
    destination = collection(*([{"external": "a"}, {"external": "b"}] if missing else [{"student_id": "outside"}, {"student_id": "outside"}]))
    destination.index_specs = destination.index_specs[:1]
    plan = preview({"student_id": "new", "email": "a"}); review = checked(plan, destination)
    report = review["report"]["unique_validation"]
    assert report["status"] == "blocked" and report["issues"][0]["kind"] == "index_build"
    with pytest.raises(ComparisonStale): import_comparison(plan, destination, review)
    assert_no_writes(destination)


def test_required_index_name_collision_is_blocked_without_changing_it():
    destination = collection(); destination.index_specs[1]["unique"] = False
    report = checked(preview({"student_id": "1"}), destination)["report"]["unique_validation"]
    assert report["status"] == "blocked" and report["issues"][0]["kind"] == "index_definition"
    assert_no_writes(destination)


def test_index_change_and_compound_field_order_change_invalidate_approval():
    destination = collection(indexes=[unique(key={"email": 1, "campus": 1})]); plan = preview({"student_id": "1", "email": "a"})
    review = checked(plan, destination)
    destination.index_specs[-1]["key"] = {"campus": 1, "email": 1}
    with pytest.raises(ComparisonStale, match="index definitions"):
        import_comparison(plan, destination, review)
    assert_no_writes(destination)


def test_new_conflict_outside_reviewed_record_keys_is_rechecked_before_import():
    destination = collection(indexes=[unique()]); plan = preview({"student_id": "1", "email": "a"})
    review = checked(plan, destination)
    destination.documents.append({"_id": ObjectId(), "student_id": "outside", "email": "a"})
    with pytest.raises(ComparisonStale, match="before import"):
        import_comparison(plan, destination, review)
    assert_no_writes(destination)


def test_preserved_fields_are_checked_and_guarded_even_without_schema_validator():
    destination = collection({"student_id": "1", "email": "preserved", "score": 1}, indexes=[unique()])
    plan = preview({"student_id": "1", "score": 2}); review = checked(plan, destination)
    assert review["report"]["destination_validation"]["status"] == "no_validator"
    destination.before_bulk = lambda c: c.documents[0].update(email="racing value")
    result = import_comparison(plan, destination, review)
    assert result["concurrent_conflicts"] == 1 and destination.documents[0]["score"] == 1


def test_snapshot_removal_checks_resulting_missing_unique_key():
    destination = collection({"student_id": "1", "email": "a", "score": 1}, {"student_id": "outside", "email": None}, indexes=[unique()])
    plan = preview({"student_id": "1", "score": 2}); plan["snapshot_fields"] = ["email"]
    assert checked(plan, destination)["report"]["unique_validation"]["status"] == "blocked"


def test_index_permission_failure_requires_its_own_acknowledgement():
    destination = collection(); destination.index_metadata_available = False
    plan = preview({"student_id": "1"}); review = checked(plan, destination)
    report = review["report"]["unique_validation"]
    assert report["status"] == "unavailable" and "private server" not in str(report)
    with pytest.raises(ComparisonStale): import_comparison(plan, destination, review, allow_unchecked_validation=True)
    assert import_comparison(plan, destination, review, allow_unchecked_indexes=True)["inserted"] == 1


def test_no_writes_skips_index_creation_and_aggregation():
    plan = preview({"student_id": "1", "email": "a"}); destination = collection(mongo_document(plan["accepted"][0]), indexes=[unique()])
    review = checked(plan, destination)
    assert review["report"]["unique_validation"]["status"] == "no_writes"
    assert not any(r[0] == "aggregate" for r in destination.reads)
    assert import_comparison(plan, destination, review)["unchanged"] == 1
    assert_no_writes(destination)


def test_budgets_and_operational_failures_are_not_silent_passes(monkeypatch):
    import docify.unique_check as module
    destination = collection(); plan = preview({"student_id": "1"})
    monkeypatch.setattr(module, "MAX_WRITES", 0)
    assert checked(plan, destination)["report"]["unique_validation"]["status"] == "unavailable"
    monkeypatch.setattr(module, "MAX_WRITES", 1000)
    monkeypatch.setattr(module, "TOTAL_SECONDS", 0)
    assert checked(plan, destination)["report"]["unique_validation"]["status"] == "unavailable"
    monkeypatch.setattr(module, "TOTAL_SECONDS", 30)
    def fail(*args, **kwargs): raise ServerSelectionTimeoutError("private-host secret-password")
    monkeypatch.setattr(destination, "list_indexes", fail)
    with pytest.raises(ServerSelectionTimeoutError): checked(plan, destination)


def test_prepared_insert_ids_match_actual_writes_and_checks_are_read_only():
    plan = preview({"student_id": "1", "email": "$$NOW"}); destination = ReviewCollection([], exists=False)
    review = checked(plan, destination)
    assert review["report"]["unique_validation"]["status"] == "passed"
    identity = review["unique_check"]["writes"][0]["write"]["_id"]
    assert_no_writes(destination)
    assert import_comparison(plan, destination, review)["inserted"] == 1
    assert destination.documents[0]["_id"] == identity


def test_native_command_options_and_literal_values_are_bounded():
    destination = collection(indexes=[unique()]); plan = preview({"student_id": "1", "email": "$$NOW"})
    assert checked(plan, destination)["report"]["unique_validation"]["status"] == "passed"
    calls = [r for r in destination.reads if r[0] == "aggregate"]
    assert calls and all(c[2]["allowDiskUse"] is False and c[2]["maxTimeMS"] <= 5000 for c in calls)
    assert all(c[2]["collation"] == {"locale": "simple"} for c in calls)
    assert any(c[1][0].get("$documents", {}).get("$literal", [{}])[0].get("email") == "$$NOW" for c in calls)
    assert_no_writes(destination)


@pytest.mark.parametrize("limit", ["MAX_INDEXES", "COMMAND_BUDGET"])
def test_index_and_command_budgets_are_unavailable(limit, monkeypatch):
    import docify.unique_check as module
    monkeypatch.setattr(module, limit, 1)
    destination = collection(indexes=[unique()]); plan = preview({"student_id": "1", "email": "a"})
    report = checked(plan, destination)["report"]["unique_validation"]
    assert report["status"] == "unavailable" and report["requires_unchecked_confirmation"]
    assert_no_writes(destination)


def test_memory_limit_is_unavailable_and_does_not_echo_server_text(monkeypatch):
    destination = collection(); plan = preview({"student_id": "1"})
    def fail(*args, **kwargs): raise OperationFailure("private-host secret-password", code=292)
    monkeypatch.setattr(destination, "aggregate", fail)
    report = checked(plan, destination)["report"]["unique_validation"]
    assert report["status"] == "unavailable" and "private-host" not in str(report) and "secret-password" not in str(report)
    assert_no_writes(destination)
