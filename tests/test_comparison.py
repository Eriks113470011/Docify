from copy import deepcopy
from datetime import datetime, timezone

import pytest

from docify.comparison import ComparisonStale, compare_preview, expected_filter, fingerprint
from docify.engine import mongo_document
from docify.merge import build_merge_preview
from docify.models import MergePlan
from docify.mongo import import_comparison
from docify.pipelines import bind_pipeline
from comparison_support import ReviewCollection
from test_merge import merge_data
from test_pipelines import bind_request, next_data, saved_pipeline


def base_collection():
    base=build_merge_preview(*merge_data())
    return ReviewCollection([mongo_document(e) for e in base["accepted"]])


def test_acceptance_one_new_one_changed_one_unchanged(saved_pipeline):
    datasets=next_data()
    bound=bind_pipeline(saved_pipeline,datasets,bind_request(saved_pipeline,datasets))
    bound["merge_plan"]["reviewed"]=True
    preview=build_merge_preview(datasets,MergePlan.model_validate(bound["merge_plan"]))
    collection=base_collection();collection.documents[0]["external_note"]="preserve"
    old_metadata=deepcopy(collection.documents[0]["__docify"])
    review=compare_preview(preview,collection)
    assert review["report"]["summary"] == {"new":1,"changed":1,"unchanged":1,"relationship_removals":0}
    assert collection.writes == [] and collection.indexes == [] and collection.creates == []
    changed=next(c for c in review["report"]["changes"] if c["kind"]=="changed")
    assert changed["key"] == "00102"
    assert changed["fields"] == [{"path":"gpa","before_exists":True,"after_exists":True,"before":3.2,"after":3.6}]
    report=import_comparison(preview,collection,review)
    assert report["inserted"]==1 and report["modified"]==1 and report["unchanged"]==1 and report["complete"]
    assert len(collection.documents)==3
    assert collection.documents[0]["external_note"]=="preserve"
    assert collection.documents[0]["__docify"]==old_metadata
    again=compare_preview(preview,collection)
    assert again["report"]["summary"]["unchanged"]==3
    old_write_count=len(collection.writes)
    assert import_comparison(preview,collection,again)["attempted"]==0
    assert len(collection.writes)==old_write_count


def test_relationship_removals_show_before_and_after():
    datasets,plan=merge_data()
    collection=base_collection()
    datasets[1].records=datasets[1].records[:1]
    datasets[2].records=datasets[2].records[:1]
    preview=build_merge_preview(datasets,plan)
    review=compare_preview(preview,collection)
    assert review["report"]["summary"]["relationship_removals"]==3
    ana=next(c for c in review["report"]["changes"] if c["key"]=="00101")
    enrollment=next(f for f in ana["fields"] if f["path"]=="enrollments")
    assert enrollment["removed_items"][0]["enrollment_id"]=="E002"
    sam=next(c for c in review["report"]["changes"] if c["key"]=="00102")
    assert next(f for f in sam["fields"] if f["path"]=="address")["removed_relationship"]


def test_modified_child_with_same_identity_is_not_reported_as_removal():
    datasets,plan=merge_data();collection=base_collection()
    datasets[2].records[0].values["Status"]="Completed"
    result=compare_preview(build_merge_preview(datasets,plan),collection)
    assert result["report"]["summary"]["relationship_removals"]==0
    changed=result["report"]["changes"][0]["fields"][0]
    assert changed["updated_items"][0]["key"]=="E001"


def test_changed_database_before_import_aborts_without_writes():
    preview=build_merge_preview(*merge_data());collection=base_collection()
    review=compare_preview(preview,collection);collection.documents[0]["gpa"]=2.0
    with pytest.raises(ComparisonStale,match="changed"):
        import_comparison(preview,collection,review)
    assert not collection.writes and not collection.indexes and not collection.creates


def test_expired_review_aborts_without_writes():
    preview=build_merge_preview(*merge_data());collection=base_collection()
    review=compare_preview(preview,collection);review["created"]-=601
    with pytest.raises(ComparisonStale,match="expired"):
        import_comparison(preview,collection,review)
    assert not collection.writes


def test_race_after_preflight_never_overwrites_changed_record():
    datasets,plan=merge_data();datasets[0].records[0].values["GPA"]="3.9"
    preview=build_merge_preview(datasets,plan);collection=base_collection();review=compare_preview(preview,collection)
    collection.before_bulk=lambda c:c.documents[0].update(gpa=1.0)
    report=import_comparison(preview,collection,review)
    assert not report["complete"] and report["concurrent_conflicts"]==1
    assert collection.documents[0]["gpa"]==1.0


def test_new_record_race_does_not_become_an_overwriting_upsert():
    preview=build_merge_preview(*merge_data());collection=ReviewCollection([],exists=False)
    review=compare_preview(preview,collection)
    collection.before_bulk=lambda c:c.documents.append({"_id":"racer","student_id":"00101","gpa":1.0})
    report=import_comparison(preview,collection,review)
    assert not report["complete"] and report["failed"][0]["code"]==11000
    assert collection.documents[0]["gpa"]==1.0
    assert "private driver text" not in str(report)


def test_existing_duplicates_and_comparison_budget_are_rejected(monkeypatch):
    import docify.comparison as module
    preview=build_merge_preview(*merge_data());collection=base_collection()
    collection.documents.append(deepcopy(collection.documents[0]))
    with pytest.raises(ValueError,match="duplicate"):
        compare_preview(preview,collection)
    monkeypatch.setattr(module,"MAX_READ_BYTES",1)
    with pytest.raises(ValueError,match="64 MiB"):
        compare_preview(preview,base_collection())


def test_fingerprint_handles_bson_date_precision_and_missing_null_guards():
    assert fingerprint(datetime(2026,1,1,0,0,0,123456,tzinfo=timezone.utc))==fingerprint(datetime(2026,1,1,0,0,0,123000))
    filters=expected_filter({"expected":{"_id":"id","a":None},"owned_fields":["a","b"]})
    assert filters["$and"]==[{"a":{"$exists":True}},{"$expr":{"$eq":["$a",{"$literal":None}]}},{"b":{"$exists":False}}]


def test_scalar_replaced_by_array_after_preflight_is_not_overwritten():
    datasets,plan=merge_data();datasets[0].records[0].values["GPA"]="3.9"
    preview=build_merge_preview(datasets,plan);collection=base_collection();review=compare_preview(preview,collection)
    collection.before_bulk=lambda c:c.documents[0].update(gpa=[3.8])
    report=import_comparison(preview,collection,review)
    assert not report["complete"] and report["concurrent_conflicts"]==1
    assert collection.documents[0]["gpa"]==[3.8]


def test_adapter_rejects_altered_preview_after_review():
    preview=build_merge_preview(*merge_data());collection=base_collection()
    review=compare_preview(preview,collection)
    preview["accepted"][0]["document"]["gpa"]=0.0
    with pytest.raises(ComparisonStale,match="Preview data"):
        import_comparison(preview,collection,review)
    assert not collection.writes
