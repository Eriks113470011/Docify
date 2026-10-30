"""Opt-in live integration. Uses and deletes only a freshly named test database."""
import os
import uuid

import pytest

from docify.engine import build_preview
from docify.mongo import import_preview


@pytest.mark.skipif(not os.getenv("DOCIFY_TEST_MONGODB_URI"), reason="No opt-in MongoDB test URI configured")
def test_live_repeat_import_and_server_validation(demo_data):
    from pymongo import MongoClient
    from pymongo.errors import WriteError
    name = "docify_test_" + uuid.uuid4().hex
    with MongoClient(os.environ["DOCIFY_TEST_MONGODB_URI"], serverSelectionTimeoutMS=5000) as client:
        try:
            collection = client[name]["students"]
            preview = build_preview(*demo_data)
            assert import_preview(preview, collection)["upserted"] == 5
            assert import_preview(preview, collection)["upserted"] == 0
            assert collection.count_documents({}) == 5
            assert collection.find_one({"student_id": "00101"})["postal_code"] == "00501"
            with pytest.raises(WriteError):
                collection.insert_one({"student_id": "bad", "first_name": "A", "last_name": "B", "gpa": 9.0})
        finally:
            client.drop_database(name)
