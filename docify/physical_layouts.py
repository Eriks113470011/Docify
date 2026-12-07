"""Measured application layouts, independent of frozen research planners.

Only fresh, explicitly owned temporary collections are benchmarked. A chosen
representation still passes the normal reviewed comparison and guarded importer.
"""
from copy import deepcopy
from itertools import combinations
from collections import defaultdict
from datetime import datetime, timedelta
import hashlib
import json
import math
import os
from pathlib import Path
import sqlite3
import statistics
import time
from typing import Literal
import uuid

from bson import BSON
from bson.codec_options import CodecOptions
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictFloat, StrictInt, model_validator

from .comparison import compare_preview, fingerprint
from .engine import mongo_document, validator_for, convert, dumps
from .models import FieldSpec, TargetSchema, PhysicalLayoutPolicy
from .mongo import import_comparison
from .pipeline_models import Destination
from .preflight import attach_preflight
from .record_keys import composite_key
from .unique_check import attach_unique_check

OPERATIONS = ("lookup", "group_read", "summary", "update", "insert")
DEFAULT_WEIGHTS = {"lookup": .2, "group_read": .5, "summary": .1, "update": .2, "insert": 0.}
GROUP_KEY = "docify_group_key"
RECORDS = "docify_records"
DOCUMENT_LIMIT = int(16 * 1024 * 1024 * .8)
PAYLOAD_LIMIT = 64 * 1024 * 1024


class SelectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    preview_id: str
    destination: Destination
    group_fields: list[str] = Field(min_length=1, max_length=3)
    goal: Literal["workload", "database-import"] = "workload"
    auto_grouping: StrictBool = False
    weights: dict[str, StrictFloat] = Field(default_factory=lambda: dict(DEFAULT_WEIGHTS))
    update_field: str | None = None
    growth_factor: StrictFloat = Field(default=2., ge=1, le=100, allow_inf_nan=False)
    trials: StrictInt = Field(default=3, ge=3, le=5)
    iterations: StrictInt = Field(default=8, ge=3, le=30)
    confirm_temporary_writes: StrictBool = False

    @model_validator(mode="after")
    def workload(self):
        if len(set(self.group_fields)) != len(self.group_fields):
            raise ValueError("Select different grouping fields")
        if set(self.weights) != set(OPERATIONS) or any(not math.isfinite(v) or not 0 <= v <= 1e6 for v in self.weights.values()) or not sum(self.weights.values()):
            raise ValueError("Supply finite nonnegative operation frequencies with a positive total")
        return self


def canonical(preview):
    return deepcopy(preview.get("layout_source") or preview)


def _business(document):
    return {k: v for k, v in document.items() if k not in {"_id", "__docify"}}


def _group_id(document, fields):
    return composite_key(document, fields)


def _field_specs(schema):
    fields = list(TargetSchema.model_validate(schema).fields)
    if schema.get("record_key_fields"):
        fields.append(FieldSpec(name="docify_key", type="string", required=True, nullable=False))
    return fields


def grouped_preview(source, settings, existing=None):
    """Upsert logical children without deleting earlier rows outside this upload."""
    existing = existing or {}
    fields = settings["group_fields"]
    key = source["schema"]["record_key"]
    groups = defaultdict(list)
    for entry in source["accepted"]:
        groups[_group_id(entry["document"], fields)].append(entry)
    specs = _field_specs(source["schema"])
    payload_specs = [f for f in specs if f.name not in fields]
    schema = TargetSchema(fields=[FieldSpec(name=GROUP_KEY, type="string", required=True, nullable=False),
        *[f.model_copy(update={"required": True, "nullable": False}) for f in specs if f.name in fields],
        FieldSpec(name=RECORDS, type="array", required=True, nullable=False,
            items=FieldSpec(name="record", type="object", nullable=False, fields=payload_specs))], record_key=GROUP_KEY)
    accepted = []
    logical_changes = 0
    for identity, entries in groups.items():
        prior = existing.get(identity)
        children = {}
        if prior:
            if not isinstance(prior.get(RECORDS), list):
                raise ValueError("Destination does not contain the selected grouped representation")
            for child in prior[RECORDS]:
                if not isinstance(child, dict) or not isinstance(child.get(key), (str, int)) or child[key] in children:
                    raise ValueError("Existing grouped records have missing or duplicate record keys")
                children[child[key]] = deepcopy(child)
        parent = {field: entries[0]["document"][field] for field in fields}
        if prior and any(prior.get(f) != parent[f] for f in fields):
            raise ValueError("Existing group identity differs from its reviewed field values")
        for entry in entries:
            row = entry["document"]
            candidate = mongo_document(entry)
            for field in fields:
                candidate.pop(field, None)
            old = children.get(row[key])
            merged = {**(old or {}), **candidate}
            if old and fingerprint(_business(old)) == fingerprint(_business(merged)):
                merged = old  # Do not rewrite unchanged provenance on a later upload.
            else:
                logical_changes += 1
            children[row[key]] = merged
        document = {GROUP_KEY: identity, **parent,
            RECORDS: [children[k] for k in sorted(children, key=lambda k: (type(k).__name__, str(k)))]}
        if len(children) > 10_000 or len(BSON.encode(document)) >= DOCUMENT_LIMIT:
            raise ValueError("Grouped destination exceeds the supported document or 10,000-child budget")
        accepted.append({"source": entries[0]["source"], "original": {"grouped_record_keys": [e["document"][key] for e in entries]},
            "document": document, "transformations": [{"generated": "reviewed-grouped-layout", "group_fields": fields}]})
    return {**deepcopy(source), "accepted": accepted, "schema": schema.model_dump(), "validator": validator_for(schema),
        "summary": {**source["summary"], "accepted": len(accepted), "logical_records": len(source["accepted"]),
                    "logical_changes": logical_changes}, "layout_source": deepcopy(source), "layout": dict(settings)}


def materialize(source, settings, existing=None):
    settings = PhysicalLayoutPolicy.model_validate(settings).model_dump()
    if settings["source_key"] != source["schema"].get("record_key") or settings["key_fields"] != source["schema"].get("record_key_fields", []):
        raise ValueError("Layout and reviewed record identity differ")
    if set(settings["group_fields"]) & {GROUP_KEY, RECORDS} or any(f not in {s.name for s in _field_specs(source["schema"])} for f in settings["group_fields"]):
        raise ValueError("Select valid grouping fields outside reserved layout names")
    if settings["layout"] == "grouped":
        identity_fields = source["schema"].get("record_key_fields") or [source["schema"]["record_key"]]
        if not set(settings["group_fields"]) <= set(identity_fields):
            raise ValueError("Grouped upserts require grouping fields from the immutable record identity")
        return grouped_preview(source, settings, existing)
    result = deepcopy(source)
    result["layout"] = dict(settings)
    result["summary"]["logical_records"] = len(source["accepted"])
    return result


def _catalog_path():
    return Path(os.getenv("DOCIFY_STATE_DIR", "docify_state")) / "layouts.sqlite3"


def _catalog_key(uri, destination):
    # A one-way identity, never the URI or its credentials, is persisted.
    return hashlib.sha256((uri + "\0" + destination["database"] + "\0" + destination["collection"]).encode()).hexdigest()


def catalog_read(uri, destination):
    path = _catalog_path()
    if not path.exists():
        return None
    with sqlite3.connect(path) as db:
        row = db.execute("SELECT settings, checksum FROM layouts WHERE id=?", (_catalog_key(uri, destination),)).fetchone()
    if row is None:
        return None
    if hashlib.sha256(row[0].encode()).hexdigest() != row[1]:
        raise ValueError("Saved destination layout failed its integrity check")
    return json.loads(row[0])


def catalog_write(uri, destination, settings):
    path = _catalog_path(); path.parent.mkdir(parents=True, exist_ok=True)
    encoded = json.dumps(settings, sort_keys=True, allow_nan=False)
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE IF NOT EXISTS layouts(id TEXT PRIMARY KEY, settings TEXT NOT NULL, checksum TEXT NOT NULL)")
        db.execute("BEGIN IMMEDIATE")
        previous = db.execute("SELECT settings FROM layouts WHERE id=?", (_catalog_key(uri, destination),)).fetchone()
        if previous:
            known = json.loads(previous[0])
            if any(known[k] != settings[k] for k in ("layout", "group_fields", "source_key", "key_fields")):
                raise ValueError("Destination layout changed; choose its saved pipeline or a new collection")
        db.execute("INSERT OR REPLACE INTO layouts VALUES(?,?,?)", (_catalog_key(uri, destination), encoded, hashlib.sha256(encoded.encode()).hexdigest()))


def prepare_destination(preview, collection, uri, destination):
    source = canonical(preview)
    known = catalog_read(uri, destination)
    settings = preview.get("layout") or known
    if known and settings and any(known[k] != settings[k] for k in ("layout", "group_fields", "source_key", "key_fields")):
        raise ValueError("Destination uses a different saved layout; choose its pipeline or a new collection")
    if not settings:
        return preview
    if settings.get("source_key") != source["schema"]["record_key"] or settings.get("key_fields", []) != source["schema"].get("record_key_fields", []):
        raise ValueError("Destination layout uses a different record identity; use its saved pipeline or a new collection")
    if settings["layout"] != "grouped":
        return materialize(source, settings)
    identities = list({_group_id(e["document"], settings["group_fields"]) for e in source["accepted"]})
    existing = {}; total = 0
    for offset in range(0, len(identities), 100):
        for document in collection.find({GROUP_KEY: {"$in": identities[offset:offset + 100]}}):
            total += len(BSON.encode(document))
            if total > PAYLOAD_LIMIT:
                raise ValueError("Grouped comparison exceeds the 64 MiB destination-read budget")
            existing[document[GROUP_KEY]] = document
    prepared = materialize(source, settings, existing)
    for name in ("layout_report", "layout_destination", "pipeline_context", "matching"):
        if name in preview:
            prepared[name] = deepcopy(preview[name])
    return prepared


def add_indexes(collection, preview):
    settings = preview.get("layout")
    if not settings:
        return
    reads = settings.get("read_group_fields") or settings["group_fields"]
    paths = [(f if settings["layout"] == "flat" or f in settings["group_fields"] else f"{RECORDS}.{f}", 1) for f in reads]
    indexes = list(collection.list_indexes())
    if any(list(i["key"].items()) == paths and not i.get("partialFilterExpression") and not i.get("sparse") for i in indexes):
        return
    index_name = "docify_layout_read_" + fingerprint(paths)[:10] if settings.get("read_group_fields") else "docify_layout_group"
    if any(i["name"] == index_name for i in indexes):
        raise ValueError("The planned grouping index name is already used; choose a new collection")
    collection.create_index(paths, name=index_name)


def choose_destination(database, requested, settings, source, uri):
    """Select a compatible namespace without creating or altering a collection."""
    names = set(database.list_collection_names())
    structural = ("layout", "group_fields", "source_key", "key_fields")

    def usable(name):
        if name not in names:
            return True
        known = catalog_read(uri, {**requested, "collection": name})
        return bool(known and all(known.get(k) == settings.get(k) for k in structural))

    if usable(requested["collection"]):
        return dict(requested)
    stamp = fingerprint({"settings": {k: settings[k] for k in structural}, "schema": source["schema"]})[:10]
    suffix = f"_optimized_{settings['layout']}_{stamp}"
    stem = requested["collection"][:120 - len(suffix) - 3]
    for i in range(1, 101):
        name = stem + suffix + ("" if i == 1 else f"_{i}")
        if usable(name):
            return {**requested, "collection": name}
    raise ValueError("No compatible optimized collection name is available; choose another base collection")


def _facts(collection, source, settings):
    key = source["schema"]["record_key"]
    result = {}
    for document in collection.find({}):
        if settings["layout"] == "grouped":
            rows = [{**{f: document[f] for f in settings["group_fields"]}, **_business(c)} for c in document[RECORDS]]
        else:
            rows = [_business(document)]
        for row in rows:
            if key not in row or row[key] in result:
                raise ValueError("Layout audit found a missing or repeated logical key")
            result[row[key]] = row
    return result


def _replacement(value, spec):
    choices = list(spec.choices or [])
    if choices:
        choices = [v for v in choices if type(v) is not type(value) or v != value]
    elif type(value) is bool:
        choices = [not value]
    elif type(value) is int:
        choices = [value + 1, value - 1]
    elif type(value) is float:
        choices = [math.nextafter(value, math.inf), math.nextafter(value, -math.inf)]
    elif isinstance(value, datetime):
        choices = [value + timedelta(days=1)]
    elif isinstance(value, str):
        choices = [value + "__docify_probe"]
    else:
        choices = []
    for candidate in choices:
        try:
            candidate = convert(candidate, spec)
            if candidate != value:
                return candidate
        except (ValueError, TypeError, OverflowError):
            pass
    raise ValueError("Choose an update field that permits a different valid scalar value")


def _operation(collection, source, settings, op, index, update_field):
    rows = source["accepted"]
    entry = rows[index % len(rows)]; row = entry["document"]
    key = source["schema"]["record_key"]; group = settings["group_fields"]
    reads = settings.get("read_group_fields") or group
    identity = _group_id(row, group)
    query = {key: row[key]} if settings["layout"] == "flat" else {GROUP_KEY: identity}
    if op == "lookup":
        if settings["layout"] == "flat":
            found = collection.find_one(query)
            return _business(found) if found else None
        found = collection.find_one({**query, f"{RECORDS}.{key}": row[key]}, {RECORDS: {"$elemMatch": {key: row[key]}}, **{f: 1 for f in group}})
        return {**{f: found[f] for f in group}, **_business(found[RECORDS][0])} if found else None
    if op == "group_read":
        if settings["layout"] == "flat":
            return sorted([_business(d) for d in collection.find({f: row[f] for f in reads})], key=lambda d: str(d[key]))
        if reads == group:
            found = collection.find_one(query)
            return sorted([{**{f: found[f] for f in group}, **_business(d)} for d in found[RECORDS]], key=lambda d: str(d[key]))
        paths = {f: f if f in group else f"{RECORDS}.{f}" for f in reads}
        match = {path: row[f] for f, path in paths.items()}
        pipeline = [{"$match": match}, {"$unwind": f"${RECORDS}"}, {"$match": match},
            {"$project": {"_id": 0, "parent": {f: f"${f}" for f in group}, "record": f"${RECORDS}"}}]
        return sorted([{**d["parent"], **_business(d["record"])} for d in collection.aggregate(pipeline)], key=lambda d: str(d[key]))
    if op == "summary":
        if settings["layout"] == "flat":
            stages = [{"$group": {"_id": {f: f"${f}" for f in reads}, "count": {"$sum": 1}}}]
        elif reads == group:
            stages = [{"$project": {"_id": {f: f"${f}" for f in reads}, "count": {"$size": f"${RECORDS}"}}}]
        else:
            stages = [{"$unwind": f"${RECORDS}"}, {"$group": {"_id": {f: f"${f}" if f in group else f"${RECORDS}.{f}" for f in reads}, "count": {"$sum": 1}}}]
        return sorted(list(collection.aggregate(stages)), key=lambda d: dumps(d["_id"], sort_keys=True))
    spec = next(f for f in _field_specs(source["schema"]) if f.name == update_field)
    changed = _replacement(row[update_field], spec)
    if op == "update":
        path = update_field if settings["layout"] == "flat" else f"{RECORDS}.$[record].{update_field}"
        options = {} if settings["layout"] == "flat" else {"array_filters": [{f"record.{key}": row[key]}]}
        started = time.perf_counter()
        result = collection.update_one(query, {"$set": {path: changed}}, **options)
        elapsed = time.perf_counter() - started
        if result.modified_count != 1:
            raise ValueError("Timed update did not modify exactly one record")
        collection.update_one(query, {"$set": {path: row[update_field]}}, **options)
        return elapsed
    # Insert a distinct, typed key in the same logical group, then remove it.
    inserted = deepcopy(row)
    component = next((f for f in reversed(source["schema"].get("record_key_fields", [key])) if f not in reads), None)
    if component is None:
        raise ValueError("Insertion timing needs a record-key component outside the grouping fields")
    component_spec = next(f for f in _field_specs(source["schema"]) if f.name == component)
    existing_keys = {e["document"][key] for e in rows}
    for attempt in range(len(rows) + 1):
        inserted[component] = _replacement(inserted[component], component_spec)
        if source["schema"].get("record_key_fields"):
            inserted[key] = composite_key(inserted, source["schema"]["record_key_fields"])
        if inserted[key] not in existing_keys:
            break
    else:
        raise ValueError("Cannot generate a distinct valid insertion probe")
    started = time.perf_counter()
    if settings["layout"] == "flat":
        result = collection.insert_one(inserted)
        elapsed = time.perf_counter() - started
        collection.delete_one({"_id": result.inserted_id})
    else:
        child = {f: v for f, v in inserted.items() if f not in group}
        new_identity = _group_id(inserted, group)
        result = collection.update_one({GROUP_KEY: new_identity}, {"$setOnInsert": {GROUP_KEY: new_identity, **{f: inserted[f] for f in group}}, "$push": {RECORDS: child}}, upsert=True)
        elapsed = time.perf_counter() - started
        if result.modified_count != 1 and result.upserted_id is None:
            raise ValueError("Timed insertion failed")
        inserted_parent = collection.find_one({GROUP_KEY: new_identity})
        actual = next(({**{f: inserted_parent[f] for f in group}, **_business(c)} for c in inserted_parent[RECORDS] if c[key] == inserted[key]), None)
        if fingerprint(actual) != fingerprint(inserted):
            raise ValueError("Timed insertion stored different logical facts")
        if result.upserted_id is not None:
            collection.delete_one({"_id": result.upserted_id})
        else:
            collection.update_one({GROUP_KEY: new_identity}, {"$pull": {RECORDS: {key: inserted[key]}}})
    return elapsed


def _drop_owned(database, name, identity):
    info = next(database.list_collections(filter={"name": name}), None)
    if info is None:
        return
    if identity is None or info["info"]["uuid"] != identity:
        raise ValueError("Temporary collection identity changed; cleanup requires review: " + name)
    database.drop_collection(name)


def measure(source, request, database, notify=lambda *args, **kwargs: None):
    from pymongo import timeout
    if not request.confirm_temporary_writes:
        raise ValueError("Approve creation and cleanup of temporary benchmark collections")
    source = canonical(source)
    from .identity_review import has_key_conflicts
    if has_key_conflicts(source):
        raise ValueError("Resolve record identity before timing layouts; duplicate-key rejections cannot be silently excluded from measurement")
    if not source["accepted"] or source["summary"].get("unresolved_conflicts") or not source["schema"].get("record_key"):
        raise ValueError("Validate records with a stable record key and resolve conflicts first")
    schema = TargetSchema.model_validate(source["schema"])
    types = {f.name: f.type for f in schema.fields}
    if any(types.get(f) not in {"string", "integer", "date"} for f in request.group_fields):
        raise ValueError("Grouping fields must be mapped, nonempty string, integer or date values")
    for entry in source["accepted"]:
        _group_id(entry["document"], request.group_fields)
    if request.goal == "workload" and (request.weights["update"] or request.weights["insert"]):
        if request.update_field in {schema.record_key, *schema.record_key_fields, *request.group_fields} or types.get(request.update_field) not in {"string", "integer", "number", "boolean", "date"}:
            raise ValueError("Choose a mutable scalar field outside the record and grouping keys")
        for entry in source["accepted"]:
            if request.update_field not in entry["document"]:
                raise ValueError("Timed update fields must be present in sampled records")
    if sum(len(BSON.encode(mongo_document(e))) for e in source["accepted"]) > PAYLOAD_LIMIT:
        raise ValueError("Layout measurement exceeds the 64 MiB input budget")
    # Compare against the same BSON date/number representation returned by MongoDB.
    source = BSON(BSON.encode({"preview": source})).decode(codec_options=CodecOptions(tz_aware=True))["preview"]
    expected = {e["document"][schema.record_key]: e["document"] for e in source["accepted"]}
    common = {"group_fields": request.group_fields, "source_key": schema.record_key,
              "key_fields": schema.record_key_fields, "update_field": request.update_field}
    if request.auto_grouping:
        common["read_group_fields"] = request.group_fields
    partitions = [request.group_fields]
    if request.auto_grouping:
        identity_fields = schema.record_key_fields or [schema.record_key]
        partitions += [list(group) for width in (1, 2, 3) for group in combinations(identity_fields, width)]
    partitions = list(dict.fromkeys(tuple(g) for g in partitions))[:8]
    specifications = [("flat", request.group_fields)] + [("grouped", list(g)) for g in partitions]
    candidates = []
    for name, partition in specifications:
        settings = {**common, "layout": name, "group_fields": partition}
        label = "Indexed records" if name == "flat" else "Grouped by " + " + ".join(partition)
        try:
            prepared = materialize(source, settings)
            sizes = [len(BSON.encode(mongo_document(e))) for e in prepared["accepted"]]
            max_children = max((len(e["document"].get(RECORDS, [])) for e in prepared["accepted"]), default=0)
            if max(sizes) * (request.growth_factor if name == "grouped" else 1) >= DOCUMENT_LIMIT or max_children * request.growth_factor > 10_000:
                raise ValueError("Projected growth exceeds the document-size or child-count policy")
            if name == "grouped" and len(prepared["accepted"]) == len(source["accepted"]):
                raise ValueError("Grouping does not combine any records")
            candidates.append({"layout": name, "label": label, "group_fields": partition, "settings": settings, "preview": prepared, "trials": [],
                "storage_documents": len(prepared["accepted"]), "maximum_document_bytes": max(sizes), "projected_children": math.ceil(max_children * request.growth_factor),
                "eligible": True})
        except ValueError as error:
            candidates.append({"layout": name, "label": label, "group_fields": partition, "eligible": False, "reason": str(error), "trials": []})
    owned = {}; cleanup_failed = []; deadline = time.monotonic() + 120
    try:
        for trial in range(request.trials):
            order = candidates if trial % 2 == 0 else list(reversed(candidates))
            for candidate in order:
                if not candidate["eligible"]:
                    continue
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise ValueError("Layout measurement reached its 120-second budget")
                name = "docify_layout_" + uuid.uuid4().hex
                notify(f"Measuring {candidate['label']}, trial {trial + 1} of {request.trials}")
                with timeout(remaining):
                    preview = candidate["preview"]
                    started = time.perf_counter()
                    owned[name] = None
                    collection = database.create_collection(name, validator=preview["validator"], validationLevel="strict", validationAction="error")
                    info = next(database.list_collections(filter={"name": name}))
                    owned[name] = info["info"]["uuid"]
                    review = compare_preview(preview, collection)
                    attach_preflight(preview, collection, review)
                    attach_unique_check(preview, collection, review, mode="batched", max_writes=25_000)
                    report = import_comparison(preview, collection, review, destination_ready=lambda c, p: add_indexes(c, p))
                    load_seconds = time.perf_counter() - started
                    if not report["complete"] or fingerprint(_facts(collection, source, candidate["settings"])) != fingerprint(expected):
                        raise ValueError("Layout import failed independent logical-record equivalence checks")
                    costs = {}
                    for operation in OPERATIONS:
                        if request.goal == "database-import" or request.weights[operation] == 0:
                            continue
                        values = []
                        for repeat in range(request.iterations + 2):
                            started = time.perf_counter()
                            probe = (repeat - 2) * (len(source["accepted"]) - 1) // (request.iterations - 1) if repeat >= 2 else (0 if repeat == 0 else len(source["accepted"]) - 1)
                            result = _operation(collection, source, candidate["settings"], operation, probe, request.update_field)
                            elapsed = result if operation in {"update", "insert"} else time.perf_counter() - started
                            if repeat >= 2:
                                values.append(elapsed * 1000)
                            if operation == "lookup" and fingerprint(result) != fingerprint(source["accepted"][probe]["document"]):
                                raise ValueError("Timed lookup returned different logical facts")
                            if operation == "group_read":
                                row = source["accepted"][probe]["document"]
                                truth = sorted([e["document"] for e in source["accepted"] if all(e["document"][f] == row[f] for f in request.group_fields)], key=lambda d: str(d[schema.record_key]))
                                if fingerprint(result) != fingerprint(truth):
                                    raise ValueError("Timed group read returned different logical facts")
                            if operation == "summary":
                                truth = defaultdict(int)
                                for e in source["accepted"]:
                                    truth[dumps({f: e["document"][f] for f in request.group_fields}, sort_keys=True)] += 1
                                if {dumps(r["_id"], sort_keys=True): r["count"] for r in result} != truth:
                                    raise ValueError("Timed summary returned different logical facts")
                        costs[operation] = statistics.mean(values)
                    if fingerprint(_facts(collection, source, candidate["settings"])) != fingerprint(expected):
                        raise ValueError("Timed mutations were not restored correctly")
                    score = load_seconds * 1000 if request.goal == "database-import" else sum(request.weights[q] * costs.get(q, 0.) for q in OPERATIONS) / sum(request.weights.values())
                    stats = database.command("collStats", name)
                    candidate["trials"].append({"operation_ms": costs, "database_import_ms": load_seconds * 1000,
                        "weighted_ms": score, "storage_bytes": stats.get("storageSize"), "index_bytes": stats.get("totalIndexSize")})
                    _drop_owned(database, name, owned[name]); owned.pop(name)
        valid = [c for c in candidates if c["eligible"]]
        for candidate in valid:
            scores = [t["weighted_ms"] for t in candidate["trials"]]
            candidate.update(score_ms=statistics.median(scores), minimum_ms=min(scores), maximum_ms=max(scores))
        if not valid:
            raise ValueError("No candidate layout satisfies the declared growth budgets")
        winner = min(valid, key=lambda c: (c["score_ms"], c["layout"] != "flat", tuple(c["group_fields"])))
        for c in candidates:
            c.pop("preview", None)
        report = {"selected": winner["settings"], "candidates": candidates, "goal": request.goal,
            "input_sha256": fingerprint(expected), "operations": {"lookup": "Read one record by reviewed identity", "group_read": "Read all records in a selected group", "summary": "Count records per group", "update": "Update one non-key scalar, then restore outside the timer", "insert": "Insert a distinct record, then remove outside the timer"},
            "auto_grouping": request.auto_grouping, "workload_group_fields": request.group_fields,
            "weights": request.weights, "logical_records": len(source["accepted"]), "trials": request.trials,
            "iterations": request.iterations, "growth_factor": request.growth_factor,
            "scope": "Lowest measured median cost among eligible tested layouts on this server and uploaded batch. Warmed single-client measurements; existing destination size, concurrent traffic and untested layouts are outside this result.",
            "database_import_scope": "Destination comparison, checks, index setup and acknowledged writes; excludes earlier upload parsing/matching and human review.",
            "temporary_collections_removed": True}
        report["sha256"] = hashlib.sha256(dumps(report, sort_keys=True).encode()).hexdigest()
        return report
    finally:
        for name, identity in owned.items():
            try:
                with timeout(5):
                    _drop_owned(database, name, identity)
            except Exception:
                cleanup_failed.append(name)
        if cleanup_failed:
            raise ValueError("Temporary layout cleanup needs attention: " + ", ".join(cleanup_failed))
