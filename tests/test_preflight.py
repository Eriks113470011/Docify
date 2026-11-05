from copy import deepcopy

from bson import ObjectId
import pytest
from pymongo.errors import OperationFailure,ServerSelectionTimeoutError

from docify.comparison import ComparisonStale,compare_preview
from docify.engine import mongo_document
from docify.merge import build_merge_preview
from docify.models import MergePlan
from docify.mongo import import_comparison
from docify.preflight import attach_preflight
from docify.pipelines import bind_pipeline
from comparison_support import ReviewCollection
from test_merge import merge_data
from test_pipelines import saved_pipeline,next_data,bind_request


def collection_with_schema(minimum=0):
    baseline=build_merge_preview(*merge_data())
    collection=ReviewCollection([mongo_document(entry) for entry in baseline["accepted"]])
    collection.validator=deepcopy(baseline["validator"])
    collection.validator["$jsonSchema"]["properties"]["gpa"]["minimum"]=minimum
    return collection


def changed_preview(value="3.9"):
    datasets,plan=merge_data();datasets[0].records[0].values["GPA"]=value
    return build_merge_preview(datasets,plan)


def next_preview(pipeline):
    datasets=next_data()
    plan=bind_pipeline(pipeline,datasets,bind_request(pipeline,datasets))["merge_plan"]
    plan["reviewed"]=True
    return build_merge_preview(datasets,MergePlan.model_validate(plan))


def reviewed(preview,collection):
    review=compare_preview(preview,collection);attach_preflight(preview,collection,review)
    return review


def test_native_check_catches_gpa_before_any_writes_and_cannot_be_overridden(saved_pipeline):
    preview=next_preview(saved_pipeline);collection=collection_with_schema(3.0)
    before=deepcopy(collection.documents)
    review=reviewed(preview,collection);report=review["report"]["destination_validation"]
    assert report["status"]=="blocked" and report["checked"]==2 and report["failed"]==1 and report["passed"]==1
    assert report["unchanged_skipped"]==1 and report["can_import"] is False
    assert report["issues"][0]["key"]=="00103"
    issue=next(i for i in report["issues"][0]["issues"] if i["field"]=="gpa")
    assert issue["expected"]=="minimum: 3.0" and issue["received_value"]==2.9
    assert collection.documents==before and not collection.writes and not collection.indexes and not collection.creates
    with pytest.raises(ComparisonStale,match="validation rejected"):
        import_comparison(preview,collection,review,allow_unchecked_validation=True)
    assert not collection.writes and not collection.indexes and not collection.creates


def test_complete_update_image_retains_fields_owned_outside_docify():
    collection=collection_with_schema()
    collection.documents[0]["external_requirement"]="preserved"
    schema=collection.validator["$jsonSchema"]
    schema["required"].append("external_requirement")
    schema["properties"]["external_requirement"]={"bsonType":"string"}
    preview=changed_preview();review=reviewed(preview,collection)
    assert review["report"]["destination_validation"]["status"]=="passed"
    assert import_comparison(preview,collection,review)["modified"]==1
    assert collection.documents[0]["external_requirement"]=="preserved"


def test_new_collection_checks_proposed_validator_and_reuses_prepared_ids():
    preview=build_merge_preview(*merge_data());collection=ReviewCollection([],exists=False)
    review=reviewed(preview,collection)
    report=review["report"]["destination_validation"]
    assert report["status"]=="passed" and report["rule_source"]=="new_collection" and report["checked"]==2
    ids={w["write"]["_id"] for w in review["preflight"]["writes"]}
    assert not collection.creates and not collection.indexes and not collection.writes
    result=import_comparison(preview,collection,review)
    assert result["inserted"]==2 and result["validator_installed"]
    assert {d["_id"] for d in collection.documents}==ids


@pytest.mark.parametrize("change",["validator","level","action","collation","uuid"])
def test_policy_changes_require_recomparison_before_writes(change):
    collection=collection_with_schema();preview=changed_preview();review=reviewed(preview,collection)
    if change=="validator":collection.validator["$jsonSchema"]["properties"]["gpa"]["minimum"]=4
    elif change=="level":collection.validation_level="off"
    elif change=="action":collection.validation_action="warn"
    elif change=="collation":collection.collation={"locale":"en","strength":2}
    else:collection.collection_uuid=ObjectId()
    with pytest.raises(ComparisonStale,match="settings or collection identity changed"):import_comparison(preview,collection,review)
    assert not collection.writes and not collection.indexes and not collection.creates


def test_preserved_field_change_after_review_is_stale():
    collection=collection_with_schema();preview=changed_preview();review=reviewed(preview,collection)
    collection.documents[0]["external_note"]="added after review"
    with pytest.raises(ComparisonStale,match="complete destination document changed"):import_comparison(preview,collection,review)
    assert not collection.writes and not collection.indexes


def test_full_document_condition_catches_race_after_preflight():
    collection=collection_with_schema();preview=changed_preview();review=reviewed(preview,collection)
    collection.before_bulk=lambda c:c.documents[0].update(external_note="racing writer")
    result=import_comparison(preview,collection,review)
    assert not result["complete"] and result["concurrent_conflicts"]==1
    assert collection.documents[0]["gpa"]==3.8 and collection.documents[0]["external_note"]=="racing writer"


@pytest.mark.parametrize("unavailable",["metadata","aggregation","combined_validator"])
def test_unavailable_checks_require_explicit_acknowledgement(unavailable):
    preview=build_merge_preview(*merge_data());collection=collection_with_schema();collection.documents=[]
    if unavailable=="metadata":collection.metadata_available=False
    elif unavailable=="aggregation":collection.aggregation_available=False
    else:collection.validator={"$and":[collection.validator]}
    review=reviewed(preview,collection)
    report=review["report"]["destination_validation"]
    assert report["status"]=="unavailable" and report["requires_unchecked_confirmation"]
    assert "private server" not in str(report)
    with pytest.raises(ComparisonStale,match="explicitly acknowledge"):import_comparison(preview,collection,review)
    assert not collection.writes and not collection.indexes
    assert import_comparison(preview,collection,review,allow_unchecked_validation=True)["inserted"]==2


def test_moderate_skips_updates_to_already_invalid_existing_documents():
    collection=collection_with_schema(4.0);collection.validation_level="moderate"
    preview=changed_preview();review=reviewed(preview,collection)
    report=review["report"]["destination_validation"]
    assert report["checked"]==0 and report["skipped_existing"]==1 and report["can_import"]
    assert report["status"]=="not_enforced"
    assert import_comparison(preview,collection,review)["modified"]==1


def test_moderate_still_rejects_invalid_updates_to_previously_valid_documents():
    collection=collection_with_schema(3.0);collection.validation_level="moderate"
    report=reviewed(changed_preview("2.9"),collection)["report"]["destination_validation"]
    assert report["checked"]==1 and report["failed"]==1 and report["skipped_existing"]==0


def test_warn_reports_violations_without_claiming_success_or_blocking(saved_pipeline):
    collection=collection_with_schema(3.0);collection.validation_action="warn"
    preview=next_preview(saved_pipeline);review=reviewed(preview,collection)
    report=review["report"]["destination_validation"]
    assert report["status"]=="warning" and report["warnings"]==1 and report["failed"]==0 and report["can_import"]
    assert import_comparison(preview,collection,review)["inserted"]==1


@pytest.mark.parametrize("mode",["off","no_validator","unchanged"])
def test_checks_not_required_do_not_run_aggregation(mode):
    collection=collection_with_schema();preview=changed_preview()
    if mode=="off":collection.validation_level="off"
    elif mode=="no_validator":collection.validator={}
    else:preview=build_merge_preview(*merge_data())
    report=reviewed(preview,collection)["report"]["destination_validation"]
    assert report["can_import"] and report["checked"]==0
    assert not any(read[0]=="aggregate" for read in collection.reads)


def test_full_schema_alternatives_are_checked_even_when_explanation_is_unavailable():
    collection=collection_with_schema()
    collection.validator={"$jsonSchema":{"anyOf":[{"required":["missing_a"]},{"required":["missing_b"]}]}}
    report=reviewed(changed_preview(),collection)["report"]["destination_validation"]
    assert report["status"]=="blocked" and report["failed"]==1
    assert not report["issues"][0]["details_available"]


def test_literal_payloads_and_collection_collation_are_preserved():
    datasets,plan=merge_data();datasets[0].records[0].values["First Name"]="$$NOW"
    collection=collection_with_schema();collection.collation={"locale":"en","strength":2,"version":"test-version"}
    report=reviewed(build_merge_preview(datasets,plan),collection)["report"]["destination_validation"]
    assert report["status"]=="passed"
    calls=[read for read in collection.reads if read[0]=="aggregate"]
    assert calls[0][1][0]["$documents"]["$literal"][0]["first_name"]=="$$NOW"
    assert calls[0][2]["collation"]=={"locale":"en","strength":2}
    assert calls[0][2]["allowDiskUse"] is False and calls[0][2]["maxTimeMS"]<=5000


def test_command_and_full_read_budgets_are_explicitly_unavailable(monkeypatch):
    import docify.preflight as module
    collection=collection_with_schema();preview=changed_preview()
    monkeypatch.setattr(module,"FULL_READ_BUDGET",1)
    report=reviewed(preview,collection)["report"]["destination_validation"]
    assert report["status"]=="unavailable" and "64 MiB" in report["note"]
    monkeypatch.setattr(module,"FULL_READ_BUDGET",64*1024*1024)
    monkeypatch.setattr(module,"COMMAND_BUDGET",1)
    report=reviewed(preview,collection)["report"]["destination_validation"]
    assert report["status"]=="unavailable" and "14 MiB" in report["note"]
    empty=ReviewCollection([],exists=False)
    report=reviewed(build_merge_preview(*merge_data()),empty)["report"]["destination_validation"]
    assert report["status"]=="unavailable" and "14 MiB" in report["note"]
    assert not collection.writes


def test_batching_and_total_deadline(monkeypatch):
    import docify.preflight as module
    monkeypatch.setattr(module,"MAX_DOCUMENTS",1)
    preview=build_merge_preview(*merge_data());collection=ReviewCollection([],exists=False)
    assert reviewed(preview,collection)["report"]["destination_validation"]["checked"]==2
    calls=[read for read in collection.reads if read[0]=="aggregate"]
    assert len(calls)==2 and all(len(call[1][0]["$documents"]["$literal"])==1 for call in calls)
    monkeypatch.setattr(module,"TOTAL_SECONDS",0)
    report=reviewed(preview,collection)["report"]["destination_validation"]
    assert report["status"]=="unavailable" and "time budget" in report["note"]


def test_operational_failures_do_not_silently_become_passed_or_unchecked(monkeypatch):
    collection=collection_with_schema()
    def network(*args,**kwargs):raise ServerSelectionTimeoutError("private-host secret-password")
    monkeypatch.setattr(collection,"aggregate",network)
    with pytest.raises(ServerSelectionTimeoutError):reviewed(changed_preview(),collection)


def test_prepared_write_is_rechecked_before_import():
    collection=collection_with_schema();preview=changed_preview();review=reviewed(preview,collection)
    review["preflight"]["writes"][0]["write"]["gpa"]=1.0
    with pytest.raises(ComparisonStale,match="prepared write changed"):import_comparison(preview,collection,review)
    assert not collection.writes and not collection.indexes


def test_relationship_removals_are_checked_against_destination_requirements():
    datasets,plan=merge_data()
    datasets[1].records=datasets[1].records[:1]
    datasets[2].records=datasets[2].records[:2]
    preview=build_merge_preview(datasets,plan);collection=collection_with_schema()
    schema=collection.validator["$jsonSchema"]
    schema["required"].append("address")
    schema["properties"]["enrollments"]["minItems"]=1
    report=reviewed(preview,collection)["report"]["destination_validation"]
    assert report["status"]=="blocked" and report["failed"]==1
    failed=report["issues"][0]
    assert failed["key"]=="00102"
    assert any(issue["field"]=="address" and issue["received_type"]=="missing" for issue in failed["issues"])
    assert any(issue["field"]=="enrollments" and issue["rule"]=="minItems" for issue in failed["issues"])
    assert not collection.writes


def test_validator_sees_docify_metadata_but_report_does_not_expose_it():
    preview=build_merge_preview(*merge_data());collection=ReviewCollection([],exists=True)
    collection.validator=deepcopy(preview["validator"])
    schema=collection.validator["$jsonSchema"]
    schema["additionalProperties"]=False;schema["properties"]["_id"]={}
    # __docify is deliberately absent from the allowed property names.
    report=reviewed(preview,collection)["report"]["destination_validation"]
    assert report["status"]=="blocked" and report["failed"]==2
    assert any(issue["rule"]=="additionalProperties" for issue in report["issues"][0]["issues"])
    assert "original_json" not in str(report) and "source_hash" not in str(report)
