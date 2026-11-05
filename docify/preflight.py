"""Read-only validation of complete planned post-images through MongoDB.

Only database-level $documents/$match/$facet/$project pipelines are generated.
No test collections, writes, validator edits, $out or $merge are used.
"""
from __future__ import annotations

from copy import deepcopy
import time

from bson import BSON,ObjectId
from pymongo import ReadPreference
from pymongo.errors import OperationFailure,PyMongoError

from .comparison import ComparisonStale,fingerprint,json_safe
from .engine import mongo_document
from .schema_probes import explain_probe,schema_probes

COMMAND_BUDGET=14*1024*1024
FULL_READ_BUDGET=64*1024*1024
MAX_DOCUMENTS=100
TOTAL_SECONDS=30
COLLATION_FIELDS={"locale","caseLevel","caseFirst","strength","numericOrdering","alternate","maxVariable","normalization","backwards"}


class CheckUnavailable(Exception):
    pass


def _known_unavailable(error):
    return isinstance(error,OperationFailure) and error.code in {13,50,59,115,303,40324,40602}


def load_policy(preview,collection):
    database=collection.database.with_options(read_preference=ReadPreference.PRIMARY)
    with database.list_collections(filter={"name":collection.name},maxTimeMS=5000) as cursor:items=list(cursor)
    if len(items)>1:raise CheckUnavailable("The destination collection metadata could not be identified uniquely")
    if not items:
        return {"exists":False,"uuid":None,"type":"collection","source":"new_collection", "validator":deepcopy(preview["validator"]),
                "level":"strict","action":"error","collation":{}}
    item=items[0];options=item.get("options",{})
    return {"exists":True,"uuid":item.get("info",{}).get("uuid"),"type":item.get("type","collection"),"source":"existing_collection",
            "validator":deepcopy(options.get("validator",{})),"level":options.get("validationLevel","strict"),
            "action":options.get("validationAction","error"),"collation":deepcopy(options.get("collation",{}))}


def _full_images(collection,ids,deadline=None):
    result={};size=0
    collection=collection.with_options(read_preference=ReadPreference.PRIMARY)
    for offset in range(0,len(ids),100):
        remaining=deadline-time.monotonic() if deadline else 5
        if remaining<=0:raise CheckUnavailable("Destination validation reached its 30-second time budget; use a smaller batch")
        with collection.find({"_id":{"$in":ids[offset:offset+100]}},max_time_ms=max(1,min(5000,int(remaining*1000)))) as cursor:
            for document in cursor:
                size+=len(BSON.encode(document))
                if size>FULL_READ_BUDGET:raise CheckUnavailable("Complete update images exceed the 64 MiB preflight read budget; use a smaller batch")
                identity=fingerprint(document["_id"])
                if identity in result:raise CheckUnavailable("The destination returned ambiguous document identities")
                result[identity]=document
    return result


def _prepare_writes(preview,collection,records,deadline):
    ids=[record["expected"]["_id"] for record in records if record["kind"]=="changed"]
    existing=_full_images(collection,ids,deadline)
    writes=[]
    for record in records:
        entry=preview["accepted"][record["entry_index"]]
        before=existing.get(fingerprint(record["expected"]["_id"])) if record["kind"]=="changed" else None
        if record["kind"]=="changed":
            owned={key:value for key,value in (before or {}).items() if key=="_id" or key in record["owned_fields"]}
            if fingerprint(owned)!=record["fingerprint"]:
                raise ComparisonStale("Destination data changed while preparing validation; compare again. No document writes were attempted.")
        write=mongo_document(entry)
        if before is None:write={"_id":ObjectId(),**write}
        after={**(before or {}),**write}
        for field in preview.get("snapshot_fields",[]):
            if field not in entry["document"]:after.pop(field,None)
        if before is not None:
            update={"$set":write}
            absent={field:"" for field in preview.get("snapshot_fields",[]) if field not in entry["document"]}
            if absent:update["$unset"]=absent
            query={"_id":before["_id"],"$expr":{"$eq":["$$ROOT",{"$literal":before}]}}
            if len(BSON.encode({"q":query,"u":update,"upsert":False}))>COMMAND_BUDGET:
                raise CheckUnavailable("A guarded update exceeds the 14 MiB preflight budget; reduce document size before checking again")
        writes.append({"entry_index":record["entry_index"],"before":before,"write":write,"candidate":after})
    return writes


def _aggregate(collection,documents,stages,policy,deadline):
    remaining=deadline-time.monotonic()
    if remaining<=0:raise CheckUnavailable("Destination validation reached its 30-second time budget; use a smaller batch")
    pipeline=[{"$documents":{"$literal":documents}},*stages]
    options={"maxTimeMS":max(1,min(5000,int(remaining*1000))),"allowDiskUse":False}
    collation={k:v for k,v in policy["collation"].items() if k in COLLATION_FIELDS}
    if collation:options["collation"]=collation
    command={"aggregate":1,"pipeline":pipeline,"cursor":{},**options}
    if len(BSON.encode(command))>COMMAND_BUDGET:raise CheckUnavailable("A validation command exceeds the 14 MiB preflight budget; use a smaller batch")
    database=collection.database.with_options(read_preference=ReadPreference.PRIMARY)
    with database.aggregate(pipeline,**options) as cursor:return list(cursor)


def _batches(documents,overhead=0):
    batch=[];size=0
    for document in documents:
        amount=len(BSON.encode(document))+16
        if batch and (len(batch)>=MAX_DOCUMENTS or size+amount+overhead>COMMAND_BUDGET):
            yield batch;batch=[];size=0
        batch.append(document);size+=amount
    if batch:yield batch


def _invalid_ids(collection,documents,schema,policy,deadline):
    stages=[{"$match":{"$nor":[{"$jsonSchema":schema}]}},{"$project":{"_id":1}}]
    invalid=set()
    overhead=len(BSON.encode({"stages":stages}))+2048
    for batch in _batches(documents,overhead):
        expected={fingerprint(d["_id"]) for d in batch}
        for row in _aggregate(collection,batch,stages,policy,deadline):
            identity=fingerprint(row.get("_id"))
            if identity not in expected:raise CheckUnavailable("MongoDB returned an unexpected validation identity")
            invalid.add(identity)
    return invalid


def _diagnostics(preview,collection,writes,invalid,schema,policy,deadline):
    probes=schema_probes(schema)
    facets={f"rule_{i}":[{"$match":{"$nor":[{"$jsonSchema":p["schema"]}]}},{"$project":{"_id":1}}] for i,p in enumerate(probes)}
    issues={identity:[] for identity in invalid}
    lookup={fingerprint(w["candidate"]["_id"]):preview["accepted"][w["entry_index"]] for w in writes}
    documents=[w["candidate"] for w in writes if fingerprint(w["candidate"]["_id"]) in invalid]
    if not facets:return issues,False
    stages=[{"$facet":facets}];overhead=len(BSON.encode({"stages":stages}))+2048
    complete=True
    try:
        for batch in _batches(documents,overhead):
            rows=_aggregate(collection,batch,stages,policy,deadline)
            if len(rows)!=1:raise CheckUnavailable("Detailed validation explanations were not returned")
            for i,probe in enumerate(probes):
                for row in rows[0].get(f"rule_{i}",[]):
                    identity=fingerprint(row.get("_id"))
                    if identity in issues:
                        for issue in explain_probe(probe,lookup[identity]):
                            if issue not in issues[identity] and len(issues[identity])<40:issues[identity].append(issue)
    except (CheckUnavailable,PyMongoError):complete=False
    return issues,complete


def attach_preflight(preview,collection,review):
    selected=[r for r in review["records"] if r["kind"]!="unchanged"]
    report={"status":"unavailable","engine":"mongodb_json_schema","checked":0,"passed":0,"failed":0,"warnings":0,
            "skipped_existing":0,"unchanged_skipped":len(review["records"])-len(selected),"can_import":False,
            "requires_unchecked_confirmation":True,"issues":[],"note":""}
    state={"policy":None,"writes":[],"report":report}
    review["preflight"]=state;review["report"]["destination_validation"]=report
    deadline=time.monotonic()+TOTAL_SECONDS
    try:
        policy=load_policy(preview,collection);state["policy"]=policy
        report.update(rule_source=policy["source"],validation_level=policy["level"],validation_action=policy["action"],policy_hash=fingerprint(policy))
        if not selected:
            report.update(status="no_writes",can_import=True,requires_unchecked_confirmation=False,note="No document writes are planned; unchanged documents are not revalidated.")
            return
        if policy["type"]!="collection":raise CheckUnavailable("Destination schema checks support ordinary collections only")
        if policy["level"]=="off" or not policy["validator"]:
            report.update(status="not_enforced" if policy["level"]=="off" else "no_validator",can_import=True,
                          requires_unchecked_confirmation=False,note="The destination does not enforce a schema validator for this batch.")
            return
        if policy["level"] not in {"strict","moderate","constraint"} or policy["action"] not in {"error","warn","errorAndLog"}:
            raise CheckUnavailable("The destination uses validation settings this preflight does not support")
        validator=policy["validator"]
        if not isinstance(validator,dict) or set(validator)!={"$jsonSchema"} or not isinstance(validator["$jsonSchema"],dict):
            raise CheckUnavailable("This preflight supports standalone $jsonSchema validators; query or combined validators remain unchecked")
        schema=validator["$jsonSchema"]
        writes=_prepare_writes(preview,collection,selected,deadline)
        skipped=set()
        if policy["level"]=="moderate":
            old=[w["before"] for w in writes if w["before"] is not None]
            skipped=_invalid_ids(collection,old,schema,policy,deadline)
        eligible=[w for w in writes if w["before"] is None or fingerprint(w["before"]["_id"]) not in skipped]
        invalid=_invalid_ids(collection,[w["candidate"] for w in eligible],schema,policy,deadline)
        explanations,details_complete=_diagnostics(preview,collection,eligible,invalid,schema,policy,deadline) if invalid else ({},True)
        for write in eligible:
            identity=fingerprint(write["candidate"]["_id"])
            if identity in invalid:
                entry=preview["accepted"][write["entry_index"]]
                report["issues"].append({"key":entry["document"][preview["schema"]["record_key"]],"source":entry["source"],
                                         "issues":explanations[identity],"details_available":bool(explanations[identity])})
        warning=policy["action"]=="warn"
        report.update(status="warning" if invalid and warning else "blocked" if invalid else "passed" if eligible else "not_enforced",
                      checked=len(eligible),passed=len(eligible)-len(invalid),failed=0 if warning else len(invalid),warnings=len(invalid) if warning else 0,
                      skipped_existing=len(skipped),can_import=not invalid or warning,requires_unchecked_confirmation=False,
                      details_complete=details_complete,note="MongoDB checked the full planned documents against the destination JSON schema. Explanations cover up to 64 common rules; the full schema decides pass/fail. Other write failures and later concurrent changes remain possible.")
        if warning and invalid:report["note"]+=" The destination is configured to warn rather than reject schema violations."
        if skipped:report["note"]+=" Moderate validation skips updates to existing documents that already violate the validator."
        if not details_complete:report["note"]+=" Some field explanations are unavailable; the full-schema result still determines this outcome."
        for write in writes:write.pop("candidate",None)
        state["writes"]=writes
    except CheckUnavailable as error:
        report.update(status="unavailable",note=str(error),can_import=False,requires_unchecked_confirmation=True)
    except PyMongoError as error:
        if not _known_unavailable(error):raise
        reason=("MongoDB's read-only check reached its operation time limit; use a smaller batch." if error.code==50 else
                "MongoDB denied permission to inspect destination rules or run the read-only schema check." if error.code==13 else
                "MongoDB could not run the read-only validation check. It requires MongoDB 6.0+ with permission to inspect collection rules and run schema checks.")
        report.update(status="unavailable",note=reason,can_import=False,requires_unchecked_confirmation=True)
    finally:
        # The ten-minute approval period starts after the read-only checks finish.
        review["created"]=time.monotonic()
    # Only safe, JSON-ready report data is exported. Native policy/IDs/images stay private.
    safe=json_safe(report);state["report"]=safe;review["report"]["destination_validation"]=safe


def verify_preflight(preview,collection,review,allow_unchecked=False):
    state=review.get("preflight")
    if state is None:return  # Compatibility for internal V0.3/V0.4 adapter callers.
    report=state["report"]
    if report["status"]=="blocked":
        raise ComparisonStale("Destination validation rejected planned documents; correct the sources and compare again. No document writes were attempted.")
    if report["requires_unchecked_confirmation"] and not allow_unchecked:
        raise ComparisonStale("Destination validation is unavailable; explicitly acknowledge the unchecked rules or fix the check and compare again. No document writes were attempted.")
    try:
        try:current=load_policy(preview,collection)
        except PyMongoError as error:
            if state["policy"] is None and _known_unavailable(error):return
            raise
        if fingerprint(current)!=fingerprint(state["policy"]):
            raise ComparisonStale("Destination validation settings or collection identity changed; compare again. No document writes were attempted.")
        writes=state["writes"]
        existing=_full_images(collection,[w["before"]["_id"] for w in writes if w["before"] is not None],time.monotonic()+TOTAL_SECONDS)
        for write in writes:
            expected_write=mongo_document(preview["accepted"][write["entry_index"]])
            prepared={k:v for k,v in write["write"].items() if k!="_id"}
            if fingerprint(prepared)!=fingerprint(expected_write):
                raise ComparisonStale("The prepared write changed after destination validation; compare again. No document writes were attempted.")
            before=write["before"]
            if before is not None and fingerprint(existing.get(fingerprint(before["_id"])))!=fingerprint(before):
                raise ComparisonStale("A complete destination document changed since validation; compare again. No document writes were attempted.")
    except (CheckUnavailable,PyMongoError) as error:
        raise ComparisonStale("Destination validation could not be rechecked; compare again. No document writes were attempted.") from error
