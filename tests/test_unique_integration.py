"""Opt-in MongoDB 6.0+ checks, restricted to fresh disposable test databases."""
import os
import uuid

import pytest

from docify.comparison import ComparisonStale
from docify.mongo import import_comparison
from test_unique_check import checked, preview

pytestmark = pytest.mark.skipif(not os.getenv("DOCIFY_TEST_MONGODB_URI"), reason="No opt-in MongoDB test URI configured")


@pytest.fixture
def live_collection():
    from pymongo import MongoClient
    name = "docify_test_" + uuid.uuid4().hex
    with MongoClient(os.environ["DOCIFY_TEST_MONGODB_URI"], serverSelectionTimeoutMS=5000, tz_aware=True) as mongo:
        try: yield mongo[name]["students"]
        finally: mongo.drop_database(name)


def test_live_unique_conflicts_and_corrected_import(live_collection):
    collection = live_collection
    collection.create_index("student_id", unique=True, name="owner_record_key")
    collection.create_index("email", unique=True)
    collection.insert_one({"student_id": "outside", "email": "taken@example.com"})
    plan = preview({"student_id": "1", "email": "same@example.com"}, {"student_id": "2", "email": "same@example.com"},
                   {"student_id": "3", "email": "taken@example.com"})
    review = checked(plan, collection); report = review["report"]["unique_validation"]
    assert report["status"] == "blocked" and report["conflicts"] == 3
    with pytest.raises(ComparisonStale): import_comparison(plan, collection, review, allow_unchecked_indexes=True)
    assert collection.count_documents({}) == 1
    plan = preview({"student_id": "1", "email": "$$NOW"}); review = checked(plan, collection)
    assert review["report"]["unique_validation"]["status"] == "passed"
    assert import_comparison(plan, collection, review)["inserted"] == 1
    assert collection.find_one({"student_id": "1"})["email"] == "$$NOW"
    assert "student_id_1" not in collection.index_information()


def test_live_compound_sparse_and_null_semantics(live_collection):
    collection = live_collection
    collection.create_index("student_id", unique=True)
    collection.create_index([("email", 1), ("campus", -1)], unique=True, sparse=True)
    collection.insert_many([{"student_id": "outside"}, {"student_id": "taken", "email": "a", "campus": "north"}])
    plan = preview({"student_id": "1"}, {"student_id": "2"}, {"student_id": "3", "email": "a", "campus": "south"})
    assert checked(plan, collection)["report"]["unique_validation"]["status"] == "passed"
    null_plan = preview({"student_id": "4", "email": None}, {"student_id": "5", "campus": None})
    assert checked(null_plan, collection)["report"]["unique_validation"]["conflicts"] == 2


def test_live_proposed_index_checks_all_existing_keys_and_rechecks_new_conflicts(live_collection):
    collection = live_collection
    collection.insert_many([{"student_id": "outside"}, {"student_id": "outside"}])
    plan = preview({"student_id": "new"}); review = checked(plan, collection)
    assert any(i["kind"] == "index_build" for i in review["report"]["unique_validation"]["issues"])
    assert "student_id_1" not in collection.index_information()
    collection.delete_many({})
    collection.create_index("student_id", unique=True)
    collection.create_index("email", unique=True)
    plan = preview({"student_id": "new", "email": "new@example.com"}); review = checked(plan, collection)
    assert review["report"]["unique_validation"]["status"] == "passed"
    collection.insert_one({"student_id": "racer", "email": "new@example.com"})
    with pytest.raises(ComparisonStale): import_comparison(plan, collection, review)
    assert collection.count_documents({"student_id": "new"}) == 0
