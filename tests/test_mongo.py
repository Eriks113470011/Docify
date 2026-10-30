from types import SimpleNamespace

import pytest

from docify.engine import build_preview
from docify.mongo import import_preview


class FakeCollection:
    """Contract test double; it is deliberately not a live MongoDB test."""
    name = "students"

    def __init__(self, exists=False):
        self.documents = {}
        self.indexes = []
        self.exists = exists
        self.creates = []
        self.database = self

    def list_collection_names(self):
        return [self.name] if self.exists else []

    def create_collection(self, name, **kwargs):
        self.creates.append(kwargs)
        self.exists = True

    def create_index(self, spec, **kwargs):
        self.indexes.append((spec, kwargs))

    def bulk_write(self, operations, ordered):
        assert ordered is False
        matched = modified = upserted = 0
        for operation in operations:
            assert operation._upsert is True
            key = next(iter(operation._filter.values()))
            document = operation._doc["$set"]
            if key in self.documents:
                matched += 1
                merged = {**self.documents[key], **document}
                modified += merged != self.documents[key]
                self.documents[key] = merged
            else:
                upserted += 1
                self.documents[key] = document
        return SimpleNamespace(matched_count=matched, modified_count=modified, upserted_count=upserted)


def test_repeated_import_unique_index_and_native_documents(demo_data):
    preview = build_preview(*demo_data)
    collection = FakeCollection()
    first = import_preview(preview, collection, batch_size=2)
    second = import_preview(preview, collection, batch_size=2)
    assert first["upserted"] == 5 and first["validator_installed"]
    assert second["upserted"] == 0 and second["matched"] == 5
    assert second["modified"] == 0 and not second["validator_installed"]
    assert len(collection.documents) == 5
    assert collection.indexes[0] == ([("student_id", 1)], {"unique": True})
    assert len(collection.creates) == 1


def test_existing_validator_is_preserved(demo_data):
    collection = FakeCollection(exists=True)
    assert not import_preview(build_preview(*demo_data), collection)["validator_installed"]
    assert not collection.creates


def test_import_requires_key(demo_data):
    preview = build_preview(*demo_data)
    preview["schema"]["record_key"] = None
    with pytest.raises(ValueError, match="unique record key"):
        import_preview(preview, FakeCollection())
