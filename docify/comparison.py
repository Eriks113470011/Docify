"""Read-only MongoDB comparisons and expected-value checks for reviewed writes."""
from __future__ import annotations

import hashlib
import json
import time
from collections import Counter

from bson import BSON, json_util

REVIEW_SECONDS = 600
MAX_READ_BYTES = 64 * 1024 * 1024


class ComparisonStale(ValueError):
    pass


def json_safe(value):
    return json.loads(json_util.dumps(value, json_options=json_util.RELAXED_JSON_OPTIONS))


def _ordered(value):
    if isinstance(value, dict):
        return {key: _ordered(value[key]) for key in sorted(value)}
    if isinstance(value, list):
        return [_ordered(item) for item in value]
    return value


def fingerprint(value):
    # BSON normalizes dates to the precision that MongoDB actually stores.
    return hashlib.sha256(BSON.encode({"value": _ordered(value)})).hexdigest()


def typed_key(value):
    if isinstance(value, str):
        return "string", value
    if isinstance(value, int) and not isinstance(value, bool):
        return "integer", int(value)
    raise ValueError("Record keys must be strings or integers")


def owned_fields(preview, entry):
    return sorted(set(entry["document"]) | set(preview.get("snapshot_fields", [])))


def _basis(document, fields):
    if document is None:
        return None
    return {k: v for k, v in document.items() if k == "_id" or k in fields}


def fetch_existing(preview, collection):
    key = preview["schema"].get("record_key")
    if not key:
        raise ValueError("Choose a unique record key before comparing with MongoDB")
    fields = {"_id", key}
    values = []
    for entry in preview["accepted"]:
        fields.update(owned_fields(preview, entry))
        values.append(entry["document"][key])
    found, size = {}, 0
    for offset in range(0, len(values), 500):
        with collection.find({key: {"$in": values[offset:offset + 500]}}, {f: 1 for f in fields}) as cursor:
            for document in cursor:
                size += len(BSON.encode(document))
                if size > MAX_READ_BYTES:
                    raise ValueError("Comparison exceeds the 64 MiB database-read limit; use a smaller batch")
                identity = typed_key(document[key])
                if identity in found:
                    raise ValueError("The destination contains duplicate record keys; resolve those records before comparing")
                found[identity] = document
    return found


def _array_delta(before, after, identity):
    if identity and all(isinstance(item, dict) and identity in item for item in before + after):
        old = {fingerprint(item[identity]): item for item in before}
        new = {fingerprint(item[identity]): item for item in after}
        if len(old) == len(before) and len(new) == len(after):
            return {"removed_items": [v for k, v in old.items() if k not in new],
                    "added_items": [v for k, v in new.items() if k not in old],
                    "updated_items": [{"key": new[k][identity], "before": old[k], "after": new[k]}
                                      for k in old if k in new and fingerprint(old[k]) != fingerprint(new[k])]}
    new_counts = Counter(fingerprint(item) for item in after)
    old_counts = Counter(fingerprint(item) for item in before)
    removed, added = [], []
    for item in before:
        k = fingerprint(item)
        if new_counts[k]:
            new_counts[k] -= 1
        else:
            removed.append(item)
    for item in after:
        k = fingerprint(item)
        if old_counts[k]:
            old_counts[k] -= 1
        else:
            added.append(item)
    return {"removed_items": removed, "added_items": added, "updated_items": []}


def field_changes(before, after, snapshot_fields, child_keys):
    result = []

    def walk(old, new, path="", depth=0):
        for field in sorted(set(old) | set(new)):
            label = path + "." + field if path else field
            old_exists, new_exists = field in old, field in new
            a, b = old.get(field), new.get(field)
            if old_exists == new_exists and fingerprint(a) == fingerprint(b):
                continue
            if old_exists and new_exists and isinstance(a, dict) and isinstance(b, dict) and depth < 8:
                walk(a, b, label, depth + 1)
                continue
            item = {"path": label, "before_exists": old_exists, "after_exists": new_exists, "before": a, "after": b}
            if label in snapshot_fields:
                if isinstance(a, list) and isinstance(b, list):
                    item.update(_array_delta(a, b, child_keys.get(label)))
                elif old_exists and not new_exists:
                    item["removed_relationship"] = True
            result.append(item)
    walk(before, after)
    return result


def compare_preview(preview, collection):
    if not preview["accepted"]:
        raise ValueError("There are no accepted documents to compare")
    if preview["summary"].get("unresolved_conflicts", 0):
        raise ValueError("Resolve or reject all conflicts before comparing with MongoDB")
    existing = fetch_existing(preview, collection)
    key = preview["schema"]["record_key"]
    child_keys = {r["target"]: r.get("child_key") for r in preview.get("merge_plan", {}).get("relationships", [])}
    records, changes, unchanged = [], [], []
    counts = {"new": 0, "changed": 0, "unchanged": 0, "relationship_removals": 0}
    for i, entry in enumerate(preview["accepted"]):
        value = entry["document"][key]
        fields = owned_fields(preview, entry)
        basis = _basis(existing.get(typed_key(value)), fields)
        before = {k: v for k, v in (basis or {}).items() if k != "_id"}
        after = {**before, **entry["document"]}
        for field in preview.get("snapshot_fields", []):
            if field not in entry["document"]:
                after.pop(field, None)
        kind = "new" if basis is None else "unchanged" if fingerprint(before) == fingerprint(after) else "changed"
        counts[kind] += 1
        records.append({"entry_index": i, "key": value, "kind": kind, "owned_fields": fields,
                        "expected": basis, "fingerprint": fingerprint(basis)})
        if kind == "unchanged":
            unchanged.append({"key": value, "source": entry["source"]})
        else:
            differences = field_changes(before, after, preview.get("snapshot_fields", []), child_keys)
            counts["relationship_removals"] += sum(len(d.get("removed_items", [])) + bool(d.get("removed_relationship")) for d in differences)
            changes.append({"key": value, "kind": kind, "source": entry["source"], "before": before,
                            "after": after, "fields": differences})
    report = json_safe({"summary": counts, "changes": changes, "unchanged": unchanged,
                        "note": "Before/after values cover fields this import would write or remove. Unchanged business data is skipped, including metadata writes."})
    return {"created": time.monotonic(), "records": records, "report": report,
            "preview_fingerprint": fingerprint({"documents": [e["document"] for e in preview["accepted"]],
                                                 "snapshot_fields": preview.get("snapshot_fields", [])})}


def verify_comparison(preview, collection, review):
    if review["preview_fingerprint"] != fingerprint({"documents": [e["document"] for e in preview["accepted"]],
                                                    "snapshot_fields": preview.get("snapshot_fields", [])}):
        raise ComparisonStale("Preview data changed since comparison; validate and compare again. No document writes were attempted.")
    if time.monotonic() - review["created"] > REVIEW_SECONDS:
        raise ComparisonStale("Database review expired after ten minutes; compare again. No document writes were attempted.")
    existing = fetch_existing(preview, collection)
    for record in review["records"]:
        current = _basis(existing.get(typed_key(record["key"])), record["owned_fields"])
        if fingerprint(current) != record["fingerprint"]:
            raise ComparisonStale("Database data changed since the review; compare again. No document writes were attempted.")


def expected_filter(record):
    expected = record["expected"]
    conditions = []
    for field in record["owned_fields"]:
        conditions.append({field: {"$exists": field in expected}})
        if field in expected:
            # Query-language $eq can match an array containing a scalar. Expression
            # equality compares the whole field instead; $literal protects values
            # such as strings beginning with '$' and objects with operator names.
            conditions.append({"$expr": {"$eq": ["$" + field, {"$literal": expected[field]}]}})
    return {"_id": expected["_id"], "$and": conditions}
