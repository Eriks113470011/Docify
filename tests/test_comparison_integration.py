"""Opt-in real MongoDB check; only a fresh, disposable database is written."""
import os
import uuid

import pytest

from docify.comparison import ComparisonStale, compare_preview
from docify.merge import build_merge_preview
from docify.models import MergePlan
from docify.mongo import import_comparison
from docify.pipelines import bind_pipeline
from test_merge import merge_data
from test_pipelines import bind_request, next_data, saved_pipeline


@pytest.mark.skipif(not os.getenv("DOCIFY_TEST_MONGODB_URI"), reason="No opt-in MongoDB test URI configured")
def test_live_reviewed_import_and_stale_review(saved_pipeline):
    from pymongo import MongoClient
    name="docify_test_"+uuid.uuid4().hex
    with MongoClient(os.environ["DOCIFY_TEST_MONGODB_URI"],serverSelectionTimeoutMS=5000,tz_aware=True) as client:
        try:
            collection=client[name]["students"]
            baseline=build_merge_preview(*merge_data())
            assert import_comparison(baseline,collection,compare_preview(baseline,collection))["inserted"]==2
            datasets=next_data()
            bound=bind_pipeline(saved_pipeline,datasets,bind_request(saved_pipeline,datasets))
            bound["merge_plan"]["reviewed"]=True
            preview=build_merge_preview(datasets,MergePlan.model_validate(bound["merge_plan"]))
            review=compare_preview(preview,collection)
            assert review["report"]["summary"]=={"new":1,"changed":1,"unchanged":1,"relationship_removals":0}
            report=import_comparison(preview,collection,review)
            assert report["complete"] and report["inserted"]==1 and report["modified"]==1 and report["unchanged"]==1
            assert collection.count_documents({})==3
            again=compare_preview(preview,collection)
            assert import_comparison(preview,collection,again)["attempted"]==0
            stale=compare_preview(preview,collection)
            collection.update_one({"student_id":"00102"},{"$set":{"gpa":2.0}})
            with pytest.raises(ComparisonStale):import_comparison(preview,collection,stale)
            assert collection.find_one({"student_id":"00102"})["gpa"]==2.0
        finally:
            client.drop_database(name)
