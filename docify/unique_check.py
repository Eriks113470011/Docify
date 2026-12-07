"""Read-only checks for ordinary unique indexes on top-level scalar fields.

MongoDB performs key grouping and destination equality matching. Unsupported
index semantics are reported explicitly, never simulated with Python equality.
"""
from copy import deepcopy
from datetime import datetime
import math
import re
import time

from bson import BSON, ObjectId
from pymongo import ReadPreference, timeout
from pymongo.errors import OperationFailure, PyMongoError

from .comparison import ComparisonStale, fingerprint, json_safe
from .engine import mongo_document
from .preflight import (CheckUnavailable, COMMAND_BUDGET, _aggregate, _full_images,
                        _known_unavailable, _prepare_writes, load_policy)

TOTAL_SECONDS = 30
MAX_WRITES = 1000
MAX_INDEXES = 32
SCALAR_TYPES = ["missing", "null", "string", "bool", "int", "long", "double", "date", "objectId"]
FIELD = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _unavailable(error):
    return _known_unavailable(error) or isinstance(error, OperationFailure) and error.code in {146, 292}


def _remaining(deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise CheckUnavailable("Unique-index checks reached the 30-second budget; use a smaller batch")
    return max(1, min(5000, int(remaining * 1000)))


def _metadata(preview, collection):
    policy = load_policy(preview, collection)
    if policy["type"] != "collection":
        raise CheckUnavailable("Unique-index checks support ordinary collections only")
    indexes = []
    if policy["exists"]:
        # list_indexes has no maxTimeMS keyword; CSOT bounds its command/cursor.
        with timeout(5), collection.with_options(read_preference=ReadPreference.PRIMARY).list_indexes() as cursor:
            for item in cursor:
                item = deepcopy(dict(item))
                item["key"] = list(item.get("key", {}).items())  # Order matters in compound definitions.
                for field in ("v", "ns"): item.pop(field, None)
                indexes.append(item)
                if len(indexes) > 128 or len(BSON.encode({"indexes": indexes})) > 1024 * 1024:
                    raise CheckUnavailable("Index metadata exceeds the preflight budget")
    return {"policy": policy, "indexes": sorted(indexes, key=lambda item: item.get("name", ""))}


def _simple(collation):
    return not collation or collation.get("locale") == "simple"


def _definitions(preview, metadata):
    key = preview["schema"]["record_key"]
    indexes = metadata["indexes"]
    default = metadata["policy"]["collation"]
    required = next((i for i in indexes if i["key"] in ([(key, 1)], [(key, -1)]) and i.get("unique")
                     and not i.get("sparse") and not i.get("partialFilterExpression")
                     and (_simple(i.get("collation", default)) and _simple(default)
                          or fingerprint(i.get("collation", default)) == fingerprint(default))), None)
    definitions = [i for i in indexes if i.get("unique") or i.get("prepareUnique") or i.get("name") == "_id_"]
    creation = None
    collision = False
    if required is None:
        creation = {"name": f"{key}_1", "key": [(key, 1)], "unique": True, "proposed": True}
        collision = any(i.get("name") == creation["name"] for i in indexes)
        definitions.append(creation)
    components = preview["schema"].get("record_key_fields", [])
    if components and not any(i["key"] == [(f, 1) for f in components] and i.get("unique")
        and not i.get("sparse") and not i.get("partialFilterExpression") and _simple(i.get("collation", default)) for i in indexes):
        definitions.append({"name": "docify_composite_identity", "key": [(f, 1) for f in components], "unique": True,
            "proposed": True, "composite_proposed": True,
            "name_collision": any(i["name"] == "docify_composite_identity" for i in indexes)})
    return definitions, creation, collision


def _unsupported(index, policy):
    if index.get("partialFilterExpression"):
        return "Partial unique indexes are not checked in V0.6"
    if not _simple(index.get("collation", policy["collation"])):
        return "Unique indexes with a non-simple collation are not checked in V0.6"
    if index.get("buildUUID"):
        return "An index build is in progress"
    if not index["key"] or any(direction not in (1, -1) or not FIELD.fullmatch(field) for field, direction in index["key"]):
        return "Only ascending/descending unique indexes on top-level fields are checked in V0.6"
    return None


def _scalar(value):
    return (value is None or isinstance(value, (str, bool, int, datetime, ObjectId))
            or isinstance(value, float) and math.isfinite(value))


def _candidate(write, preview):
    result = {**(write["before"] or {}), **write["write"]}
    entry = preview["accepted"][write["entry_index"]]
    for field in preview.get("snapshot_fields", []):
        if field not in entry["document"]: result.pop(field, None)
    return result


def _run(collection, pipeline, deadline):
    options = {"maxTimeMS": _remaining(deadline), "allowDiskUse": False, "collation": {"locale": "simple"}}
    if len(BSON.encode({"pipeline": pipeline, **options})) > COMMAND_BUDGET:
        raise CheckUnavailable("A unique-index command exceeds the 14 MiB budget; use a smaller batch")
    with collection.with_options(read_preference=ReadPreference.PRIMARY).aggregate(pipeline, **options) as cursor:
        return list(cursor)


def _existing_conflicts(collection, queries, deadline, mode):
    """Use the SAME MongoDB equality predicates in both implementations.

    A leading indexed OR narrows each batch before the facets. Each facet then
    executes the original per-record predicate, including null/missing, array,
    sparse-index and own-document exclusions. Python never emulates equality.
    """
    if mode == "row-wise":
        return [bool(_run(collection, [{"$match": q}, {"$limit": 1}, {"$project": {"_id": 1}}], deadline)) for q in queries]
    if mode != "batched":
        raise ValueError("Unique check mode must be row-wise or batched")
    result = []
    for offset in range(0, len(queries), 50):
        batch = queries[offset:offset+50]
        facets = {f"r{i}": [{"$match": query}, {"$limit": 1}, {"$project": {"_id": 1}}]
                  for i, query in enumerate(batch)}
        rows = _run(collection, [{"$match": {"$or": batch}}, {"$facet": facets}], deadline)
        if len(rows) != 1 or set(rows[0]) != set(facets) or any(not isinstance(v, list) or len(v) > 1 for v in rows[0].values()):
            raise CheckUnavailable("MongoDB did not return the complete bounded unique-check batch")
        result.extend(bool(rows[0][f"r{i}"]) for i in range(len(batch)))
    return result


def _check(preview, collection, metadata, writes, deadline, mode="row-wise"):
    definitions, creation, collision = _definitions(preview, metadata)
    report = {"status": "passed", "engine": "mongodb_scalar_unique", "checked_indexes": 0,
              "planned_documents": len(writes), "conflicts": 0, "can_import": True,
              "requires_unchecked_confirmation": False, "issues": [], "unchecked_indexes": [],
              "note": "MongoDB checked planned scalar keys against this batch and current destination data. Values held by another record must be released in a separate import. Later concurrent writes can still cause duplicate-key errors."}
    def issue(index, kind, message, write=None):
        entry = preview["accepted"][write["entry_index"]] if write is not None else None
        report["issues"].append({"index": str(index.get("name", ""))[:200], "fields": [f for f, _ in index["key"]],
                                 "kind": kind, "key": entry["document"][preview["schema"]["record_key"]] if entry else None,
                                 "source": entry["source"] if entry else None, "message": message})
    if not writes:
        report.update(status="no_writes", note="No document writes or index creation are planned.")
        return report
    if len(definitions) > MAX_INDEXES:
        raise CheckUnavailable("More than 32 unique indexes exceed the preflight budget")
    if collision:
        issue(creation, "index_definition", "The required record-key index name is already used by a different definition. Review its indexes in Compass before comparing again.")
    for index in definitions:
        if index.get("name_collision"):
            issue(index, "index_definition", "The composite-key index name is already used by another definition")
            continue
        reason = _unsupported(index, metadata["policy"])
        if reason:
            report["unchecked_indexes"].append({"index": str(index.get("name", ""))[:200], "reason": reason})
            continue
        try:
            fields = [field for field, _ in index["key"]]
            eligible = [(w, _candidate(w, preview)) for w in writes]
            if index.get("sparse"):
                eligible = [(w, d) for w, d in eligible if any(f in d for f in fields)]
            if any(not _scalar(d.get(f)) for _, d in eligible for f in fields):
                raise CheckUnavailable("Planned keys contain an array, object, or unsupported BSON value; multikey semantics remain unchecked")
            # Existing scalar queries also match array elements. Any such hit is
            # conservatively blocked; array-valued planned keys are never passed.
            rows = [{"_id": d["_id"], **{f: d[f] for f in fields if f in d}} for _, d in eligible]
            stages = [{"$group": {"_id": {f"k{i}": {"$ifNull": [f"${field}", None]} for i, field in enumerate(fields)},
                                    "rows": {"$push": "$_id"}, "count": {"$sum": 1}}}, {"$match": {"count": {"$gt": 1}}}]
            duplicates = _aggregate(collection, rows, stages, {"collation": {"locale": "simple"}}, deadline) if rows else []
            duplicate_ids = {fingerprint(identity) for group in duplicates for identity in group["rows"]}
            queries = []
            for write, document in eligible:
                if fingerprint(document["_id"]) in duplicate_ids:
                    issue(index, "incoming_duplicate", "Two or more planned records use the same unique value combination.", write)
                query = {"$and": [{field: {"$eq": document.get(field)}} for field in fields] + [{"_id": {"$ne": document["_id"]}}]}
                if index.get("sparse"):
                    query["$and"].append({"$or": [{field: {"$exists": True}} for field in fields]})
                queries.append(query)
            matches = _existing_conflicts(collection, queries, deadline, mode)
            for (write, _), conflict in zip(eligible, matches, strict=True):
                if conflict:
                    issue(index, "existing_value", "This value combination is currently held by another destination record. Correct it or release it in a separate import, then compare again.", write)
            if index.get("proposed") and metadata["policy"]["exists"] and not collision:
                # create_index runs before document writes, so inspect ALL existing
                # record keys, including records outside this uploaded batch.
                key = fields[0]
                unusual_predicate = {"$or": [{"$not": [{"$in": [{"$type": f"${field}"}, SCALAR_TYPES]}]} for field in fields]} if index.get("composite_proposed") else {"$not": [{"$in": [{"$type": f"${key}"}, SCALAR_TYPES]}]}
                unusual = _run(collection, [{"$match": {"$expr": unusual_predicate}}, {"$limit": 1}, {"$project": {"_id": 1}}], deadline)
                if unusual:
                    raise CheckUnavailable("Existing record keys contain non-scalar values; creation of the required unique index remains unchecked")
                grouping = {f"k{i}": {"$ifNull": [f"${field}", None]} for i, field in enumerate(fields)} if index.get("composite_proposed") else {"$ifNull": [f"${key}", None]}
                groups = _run(collection, [{"$group": {"_id": grouping, "count": {"$sum": 1}}},
                                           {"$match": {"count": {"$gt": 1}}}, {"$limit": 1}, {"$project": {"_id": 0, "count": 1}}], deadline)
                if groups:
                    issue(index, "index_build", "Existing records contain duplicate or missing/null record keys. The required unique index cannot be created; inspect the destination before comparing again.")
            report["checked_indexes"] += 1
        except CheckUnavailable as error:
            report["unchecked_indexes"].append({"index": str(index.get("name", ""))[:200], "reason": str(error)})
        except PyMongoError as error:
            if not _unavailable(error): raise
            report["unchecked_indexes"].append({"index": str(index.get("name", ""))[:200], "reason": "MongoDB denied or could not complete this read-only index check; check permissions, server capabilities, and batch size"})
    report["conflicts"] = len(report["issues"])
    if report["issues"]:
        report.update(status="blocked", can_import=False)
    elif report["unchecked_indexes"]:
        report.update(status="unavailable", can_import=False, requires_unchecked_confirmation=True)
    return report


def attach_unique_check(preview, collection, review, *, mode="row-wise", max_writes=None):
    if mode not in {"row-wise", "batched"}:
        raise ValueError("Unique check mode must be row-wise or batched")
    limit = MAX_WRITES if max_writes is None else max_writes
    if type(limit) is not int or not 0 <= limit <= 25_000:
        raise ValueError("Unique-check write limit must be in 0..25,000")
    state = {"metadata": None, "writes": [], "report": None, "mode": mode}
    review["unique_check"] = state
    deadline = time.monotonic() + TOTAL_SECONDS
    try:
        metadata = _metadata(preview, collection); state["metadata"] = metadata
        selected = [r for r in review["records"] if r["kind"] != "unchanged"]
        if len(selected) > limit:
            raise CheckUnavailable(f"Unique-index checks support up to {limit:,} planned writes per comparison; use a smaller batch")
        writes = deepcopy(review.get("preflight", {}).get("writes", []))
        if not writes and selected: writes = _prepare_writes(preview, collection, selected, deadline)
        for write in writes: write.pop("candidate", None)
        state["writes"] = writes
        report = _check(preview, collection, metadata, writes, deadline, mode)
        report["policy_hash"] = fingerprint(metadata)
    except (CheckUnavailable, PyMongoError) as error:
        if isinstance(error, PyMongoError) and not _unavailable(error): raise
        report = {"status": "unavailable", "engine": "mongodb_scalar_unique", "checked_indexes": 0,
                  "planned_documents": sum(r["kind"] != "unchanged" for r in review["records"]), "conflicts": 0,
                  "can_import": False, "requires_unchecked_confirmation": True, "issues": [], "unchecked_indexes": [],
                  "note": str(error) if isinstance(error, CheckUnavailable) else "MongoDB could not inspect unique indexes or complete the read-only check. Check listIndexes/read permissions, MongoDB 6.0+ support, and batch size."}
    if max_writes is not None:
        # Application execution metadata stays outside the historical benchmark
        # outcome contract, whose row-wise/batched reports remain comparable.
        report.update(check_mode=mode, write_limit=limit)
    state["report"] = json_safe(report)
    review["report"]["unique_validation"] = state["report"]
    review["created"] = time.monotonic()


def verify_unique_check(preview, collection, review, allow_unchecked=False):
    state = review.get("unique_check")
    if state is None: return  # Internal V0.3–V0.5 callers retain their contract.
    report = state["report"]
    if report["status"] == "blocked":
        raise ComparisonStale("Unique-index conflicts block this import; correct the sources or destination and compare again. No document writes were attempted.")
    if report["requires_unchecked_confirmation"] and not allow_unchecked:
        raise ComparisonStale("Unique-index checks are unavailable; explicitly acknowledge the unchecked indexes or fix the check and compare again. No document writes were attempted.")
    try:
        try: current = _metadata(preview, collection)
        except PyMongoError as error:
            if state["metadata"] is None and _unavailable(error): return
            raise
        if fingerprint(current) != fingerprint(state["metadata"]):
            raise ComparisonStale("Destination index definitions or collection settings changed; compare again. No document writes were attempted.")
        writes = state["writes"]; deadline = time.monotonic() + TOTAL_SECONDS
        existing = _full_images(collection, [w["before"]["_id"] for w in writes if w["before"] is not None], deadline)
        for write in writes:
            prepared = {k: v for k, v in write["write"].items() if k != "_id"}
            if fingerprint(prepared) != fingerprint(mongo_document(preview["accepted"][write["entry_index"]])):
                raise ComparisonStale("A prepared write changed after the index check; compare again. No document writes were attempted.")
            before = write["before"]
            if before is not None and fingerprint(existing.get(fingerprint(before["_id"]))) != fingerprint(before):
                raise ComparisonStale("A complete destination document changed after the index check; compare again. No document writes were attempted.")
        fresh = _check(preview, collection, current, writes, deadline, state.get("mode", "row-wise"))
        if fresh["status"] == "blocked" or fresh["requires_unchecked_confirmation"] and not allow_unchecked:
            raise ComparisonStale("Unique-index checks changed or could not be completed before import; compare again. No document writes were attempted.")
    except (CheckUnavailable, PyMongoError) as error:
        raise ComparisonStale("Unique indexes could not be rechecked; compare again. No document writes were attempted.") from error


def has_required_index(preview, review):
    """Reuse an equivalent full unique index even when its owner chose a name."""
    metadata = review.get("unique_check", {}).get("metadata")
    if metadata is None: return False
    _, creation, _ = _definitions(preview, metadata)
    return creation is None
