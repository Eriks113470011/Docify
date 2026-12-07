"""Production MongoDB writes. Isolated benchmark writes live in workload_mongo; previews never write."""
from __future__ import annotations

from .engine import mongo_document
from .write_errors import write_failure


def import_preview(preview: dict, collection, batch_size: int = 500) -> dict:
    from pymongo import UpdateOne
    from pymongo.errors import BulkWriteError

    key = preview["schema"].get("record_key")
    if not key:
        raise ValueError("Choose a required unique record key before importing")
    if not 1 <= batch_size <= 1000:
        raise ValueError("Batch size must be between 1 and 1000")
    entries = preview["accepted"]
    if not entries:
        raise ValueError("There are no accepted documents to import")
    if preview["summary"].get("unresolved_conflicts", 0):
        raise ValueError("Resolve or reject every merge conflict before importing")
    # Never replace a validator on an existing collection. Its owner controls it.
    created = collection.name not in collection.database.list_collection_names()
    if created:
        collection.database.create_collection(collection.name, validator=preview["validator"],
                                              validationLevel="strict", validationAction="error")
    collection.create_index([(key, 1)], unique=True)
    report = {"attempted": 0, "matched": 0, "modified": 0, "upserted": 0, "failed": [],
              "validator_installed": created, "complete": True}
    for offset in range(0, len(entries), batch_size):
        chunk = entries[offset:offset + batch_size]
        operations = []
        for entry in chunk:
            update = {"$set": mongo_document(entry)}
            absent = {field: "" for field in preview.get("snapshot_fields", []) if field not in entry["document"]}
            if absent:
                update["$unset"] = absent
            operations.append(UpdateOne({key: entry["document"][key]}, update, upsert=True))
        report["attempted"] += len(chunk)
        try:
            result = collection.bulk_write(operations, ordered=False)
            report["matched"] += result.matched_count
            report["modified"] += result.modified_count
            report["upserted"] += result.upserted_count
        except BulkWriteError as error:
            details = error.details
            report["matched"] += details.get("nMatched", 0)
            report["modified"] += details.get("nModified", 0)
            report["upserted"] += details.get("nUpserted", 0)
            for item in details.get("writeErrors", []):
                report["failed"].append(write_failure(item,chunk[item["index"]],key))
            if details.get("writeConcernErrors"):
                report["complete"] = False
                report["acknowledgement_uncertain"] = True
                report["message"] = "Write acknowledgement is uncertain; verify the collection before retrying"
                break
    report["complete"] = report["complete"] and not report["failed"]
    return report


def import_comparison(preview, collection, review, batch_size=500, *, allow_unchecked_validation=False, allow_unchecked_indexes=False, timings=None, progress=None, destination_ready=None):
    """Apply only reviewed changes; never upsert over an unexpected existing record."""
    from pymongo import InsertOne, UpdateOne
    from pymongo.errors import BulkWriteError, PyMongoError
    from .comparison import expected_filter, verify_comparison
    from .preflight import verify_preflight
    from .unique_check import verify_unique_check, has_required_index
    import time

    def mark(name, started):
        if timings is not None:
            timings[name] = timings.get(name, 0.) + time.perf_counter()-started

    def notify(stage, **counts):
        if progress is not None:
            progress(stage, **counts)

    if not 1 <= batch_size <= 1000:
        raise ValueError("Batch size must be between 1 and 1000")
    if preview["summary"].get("unresolved_conflicts", 0):
        raise ValueError("Resolve every merge conflict before importing")
    started = time.perf_counter()
    notify("Rechecking reviewed changes")
    verify_comparison(preview, collection, review)
    mark("comparison_recheck_seconds", started); started = time.perf_counter()
    notify("Rechecking destination rules")
    verify_preflight(preview,collection,review,allow_unchecked_validation)
    mark("destination_recheck_seconds", started); started = time.perf_counter()
    notify("Rechecking unique values")
    verify_unique_check(preview,collection,review,allow_unchecked_indexes)
    mark("unique_recheck_seconds", started)
    selected = [r for r in review["records"] if r["kind"] != "unchanged"]
    prepared={write["entry_index"]:write for write in (review.get("unique_check",{}).get("writes") or review.get("preflight",{}).get("writes",[]))}
    report = {"compared": len(review["records"]), "attempted": 0, "inserted": 0, "matched": 0, "modified": 0,
              "unchanged": len(review["records"]) - len(selected), "concurrent_conflicts": 0,
              "failed": [], "validator_installed": False, "complete": True,
              "chunks_completed": 0, "chunks_total": (len(selected) + batch_size - 1) // batch_size}
    if not selected:
        return report
    key = preview["schema"]["record_key"]
    started = time.perf_counter()
    created = collection.name not in collection.database.list_collection_names()
    if created:
        collection.database.create_collection(collection.name, validator=preview["validator"],
                                              validationLevel="strict", validationAction="error")
    report["validator_installed"] = created
    if not has_required_index(preview,review):
        collection.create_index([(key, 1)], unique=True)
    components = preview["schema"].get("record_key_fields", [])
    if components:
        indexes = list(collection.list_indexes())
        if not any(list(i["key"].items()) == [(f, 1) for f in components] and i.get("unique") and not i.get("sparse") and not i.get("partialFilterExpression") for i in indexes):
            collection.create_index([(f, 1) for f in components], unique=True, name="docify_composite_identity")
    if destination_ready is not None:
        destination_ready(collection, preview)
    mark("destination_setup_seconds", started)
    for offset in range(0, len(selected), batch_size):
        chunk = selected[offset:offset + batch_size]
        operations = []
        started = time.perf_counter()
        expected_updates = sum(r["kind"] == "changed" for r in chunk)
        for record in chunk:
            entry = preview["accepted"][record["entry_index"]]
            ready=prepared.get(record["entry_index"])
            document = ready["write"] if ready else mongo_document(entry)
            if record["kind"] == "new":
                operations.append(InsertOne(document))
            else:
                update = {"$set": document}
                absent = {field: "" for field in preview.get("snapshot_fields", []) if field not in entry["document"]}
                if absent:
                    update["$unset"] = absent
                condition=({"_id":ready["before"]["_id"],"$expr":{"$eq":["$$ROOT",{"$literal":ready["before"]}]}}
                           if ready and ready["before"] is not None else expected_filter(record))
                operations.append(UpdateOne(condition, update, upsert=False))
        mark("write_preparation_seconds", started)
        report["attempted"] += len(chunk)
        acknowledged_before = {key: report[key] for key in ("inserted", "matched", "modified")}
        notify("Writing reviewed documents", completed=offset, total=len(selected),
               chunk=offset // batch_size + 1, chunks_total=report["chunks_total"])
        try:
            started = time.perf_counter()
            result = collection.bulk_write(operations, ordered=False)
            mark("bulk_write_seconds", started)
            report["inserted"] += result.inserted_count
            report["matched"] += result.matched_count
            report["modified"] += result.modified_count
            report["concurrent_conflicts"] += expected_updates - result.matched_count
        except BulkWriteError as error:
            mark("bulk_write_seconds", started)
            details = error.details
            report["inserted"] += details.get("nInserted", 0)
            report["matched"] += details.get("nMatched", 0)
            report["modified"] += details.get("nModified", 0)
            failed_updates = 0
            for item in details.get("writeErrors", []):
                record = chunk[item["index"]]
                failed_updates += record["kind"] == "changed"
                entry = preview["accepted"][record["entry_index"]]
                report["failed"].append(write_failure(item,entry,key))
            report["concurrent_conflicts"] += max(0, expected_updates - details.get("nMatched", 0) - failed_updates)
            if details.get("writeConcernErrors"):
                report["complete"] = False
                report["counts_known"] = False
                report["acknowledged_before_uncertainty"] = acknowledged_before
                report["acknowledgement_uncertain"] = True
                report["message"] = "Write acknowledgement is uncertain; inspect the collection before comparing again"
                break
        except PyMongoError:
            mark("bulk_write_seconds", started)
            # Earlier acknowledged chunks remain visible. Never infer the outcome
            # of this command or retry it after a network/acknowledgement failure.
            report.update(complete=False, counts_known=False, acknowledgement_uncertain=True,
                          acknowledged_before_uncertainty=acknowledged_before,
                          message="A write outcome is uncertain. Earlier acknowledged counts are retained; compare the current database state before retrying.")
            break
        report["chunks_completed"] += 1
        notify("Writing reviewed documents", completed=min(offset + len(chunk), len(selected)),
               total=len(selected), chunk=report["chunks_completed"], chunks_total=report["chunks_total"])
    report["complete"] = report["complete"] and not report["failed"] and not report["concurrent_conflicts"]
    if report["concurrent_conflicts"]:
        report["message"] = "A reviewed record changed during import and was not overwritten; compare again"
    return report
