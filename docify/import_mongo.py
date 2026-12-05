"""Only fresh owned loopback benchmark collections; never an app destination."""
from __future__ import annotations

import uuid

from pymongo.write_concern import WriteConcern

from .engine import validator_for
from .import_corpus import native_documents

PREFIX = "docify_bench_import_"
OWNER = "__docify_benchmark_owner"


class ImportDatabase:
    def __init__(self, client, schema, initial):
        self.client, self.schema, self.initial = client, schema, initial
        self.token = uuid.uuid4().hex
        self.name = PREFIX + self.token[:16]
        self.db = client.get_database(self.name, write_concern=WriteConcern(w=1, j=True))
        self.claimed = False

    def claim(self):
        if self.name in self.client.list_database_names():
            raise ValueError("Generated import benchmark namespace exists; refusing reuse")
        self.db.create_collection(OWNER)
        self.db[OWNER].insert_one({"_id": "owner", "token": self.token, "format": "docify.import-benchmark-v1"})
        self.claimed = True
        for arm in ("automatic", "reviewed"):
            self.db.create_collection(arm, validator=validator_for(self.schema), validationLevel="strict", validationAction="error")
            self.db[arm].create_index([(self.schema.record_key, 1)], unique=True)
            documents = native_documents(self.initial)
            for offset in range(0, len(documents), 500):
                self.db[arm].insert_many(documents[offset:offset+500], ordered=True)
        return self.db

    def cleanup(self):
        if not self.claimed: return "not-claimed"
        owner = self.db[OWNER].find_one({"_id": "owner"})
        if not owner or owner.get("token") != self.token:
            raise ValueError("Import benchmark ownership changed; refusing cleanup")
        if not set(self.db.list_collection_names()) <= {OWNER, "automatic", "reviewed"}:
            raise ValueError("Unexpected collection in owned benchmark namespace; refusing cleanup")
        for name in ("automatic", "reviewed", OWNER): self.db.drop_collection(name)
        self.claimed = False
        return "owned-collections-removed"
