"""Isolated benchmark writes: generated namespaces only, never a production destination."""
from __future__ import annotations

import os
from pathlib import Path
import re
import sqlite3
import time
from urllib.parse import quote
import uuid

from bson import BSON, ObjectId
from pymongo import MongoClient
from pymongo.uri_parser import parse_uri
from pymongo.write_concern import WriteConcern

from .workload_data import FIELDS, KEYS, create_stage, fact_digest, insert_stage, stage_rows, source_rows
from .workload_design import CSV_LAYOUT, INDEXES, PHYSICAL_LAYOUTS, MAX_BSON

PREFIX = "docify_bench_v16_"
OWNER = "__docify_benchmark_owner"


def benchmark_client():
    uri=os.getenv("DOCIFY_BENCHMARK_URI","mongodb://127.0.0.1:27018/?directConnection=true")
    try:
        if not uri.startswith('mongodb://'):raise ValueError('Use a dedicated loopback MongoDB URI')
        parsed=parse_uri(uri,validate=True)
        if not uri.startswith("mongodb://") or any(host not in {"127.0.0.1","localhost","::1"} for host,_ in parsed["nodelist"]):
            raise ValueError("Use a dedicated loopback MongoDB benchmark server")
        if parsed.get("database") not in {None,"admin"}: raise ValueError("Benchmark URI must not select an existing database")
        client=MongoClient(uri,serverSelectionTimeoutMS=5000,connectTimeoutMS=5000,socketTimeoutMS=120_000,
            appname="docify-v16-isolated-benchmark",maxPoolSize=4,retryWrites=False)
        client.admin.command("ping")
        return client
    except ValueError:
        raise ValueError("DOCIFY_BENCHMARK_URI must be a valid dedicated loopback URI without a database; its value is not recorded") from None
    except Exception as error:
        raise ValueError(f"Benchmark server unavailable ({type(error).__name__}); start compose.benchmark.yaml. URI is not recorded") from None


def readonly_stage(path):
    connection=sqlite3.connect("file:"+quote(str(Path(path).resolve()))+"?mode=ro",uri=True)
    connection.row_factory=sqlite3.Row
    connection.execute("PRAGMA query_only=ON")
    return connection


def collections(layout): return ("students","courses","enrollments") if layout in {"referenced", CSV_LAYOUT} else ("students","courses")


def schema_for(table, layout):
    def properties(name): return {key:{"bsonType":["int","long"] if key in {"grade","credits"} else "string"} for key in FIELDS[name]}
    props={"_id":{"bsonType":"string"},**properties(table)}
    required=["_id",*FIELDS[table]]
    if layout=="student-embedded" and table=="students" or layout=="course-embedded" and table=="courses":
        props["enrollments"]={"bsonType":"array","items":{"bsonType":"object","required":list(FIELDS["enrollments"]),
            "properties":properties("enrollments"),"additionalProperties":False}}
        required.append("enrollments")
    return {"$jsonSchema":{"bsonType":"object","required":required,"properties":props,"additionalProperties":False}}


class OwnedDatabase:
    def __init__(self, client, *, layout, keep=False):
        if layout not in PHYSICAL_LAYOUTS: raise ValueError("Unsupported benchmark layout")
        self.client=client;self.layout=layout;self.keep=keep;self.token=uuid.uuid4().hex
        self.name=PREFIX+self.token[:16]
        self.db=client.get_database(self.name,write_concern=WriteConcern(w=1,j=True))
        self.claimed=False

    def claim(self):
        if self.name in self.client.list_database_names(): raise ValueError("Generated benchmark namespace already exists; refusing to reuse it")
        self.db.create_collection(OWNER)
        self.db[OWNER].insert_one({"_id":"owner","token":self.token,"format":"docify.database-benchmark-v1"})
        self.claimed=True
        for table in collections(self.layout):
            options = {} if self.layout == CSV_LAYOUT else {"validator": schema_for(table,self.layout)}
            self.db.create_collection(table, **options)
        return self.db

    def cleanup(self):
        if not self.claimed: return "not-claimed"
        owner=self.db[OWNER].find_one({"_id":"owner"})
        if not owner or owner.get("token")!=self.token: raise ValueError("Benchmark ownership changed; refusing cleanup")
        expected={OWNER,*collections(self.layout)}
        if not set(self.db.list_collection_names())<=expected: raise ValueError("Unexpected collection in benchmark namespace; refusing cleanup")
        if self.keep:
            self.claimed=False
            return "kept-for-inspection"
        # Only enumerated, owned collections are removed. No database-wide drop API is used.
        for table in collections(self.layout): self.db.drop_collection(table)
        self.db.drop_collection(OWNER)
        self.claimed=False
        return "owned-collections-removed"


def documents(connection, layout, table):
    embedded = table=="students" and layout=="student-embedded" or table=="courses" and layout=="course-embedded"
    for row in stage_rows(connection,table):
        if embedded:
            column=KEYS[table]
            row["enrollments"]=[dict(r) for r in connection.execute(f"SELECT * FROM enrollments WHERE {column}=? ORDER BY enrollment_id",(row[column],))]
        yield {"_id":row[KEYS[table]],**row}


def csv_fields(corpus):
    """Declared evaluation adapter; preserves source names, never invokes a matcher."""
    return {table:dict(zip(FIELDS[table],source.headers,strict=True)) for table,source in corpus.sources.items()}


def csv_documents(manifest, corpus, table):
    """Stream actual CSV bytes using explicit String/Int32 types, as in a typed Compass import."""
    fields = FIELDS[table]
    for values in source_rows(manifest, corpus, table):
        row = {}
        for canonical, header, value in zip(fields, corpus.sources[table].headers, values, strict=True):
            if canonical in {"grade", "credits"}:
                if not value.isdigit(): raise ValueError("Invalid integer in CSV import")
                value = int(value)
            row[header] = value
        yield {"_id": ObjectId(), **row}


def load_documents(db,connection,layout,*,batch_size=500,manifest=None,corpus=None):
    if not 1<=batch_size<=1000: raise ValueError("Batch size must be 1..1000")
    transform=write=0.;counts={};byte_counts={}
    for table in collections(layout):
        if layout == CSV_LAYOUT and (manifest is None or corpus is None):
            raise ValueError("CSV import requires the pinned source files")
        iterator=iter(csv_documents(manifest,corpus,table) if layout == CSV_LAYOUT else documents(connection,layout,table))
        counts[table]=0;byte_counts[table]=0;done=False
        while not done:
            before=time.perf_counter();batch=[];size=0
            while len(batch)<batch_size and size<8*1024*1024:
                row=next(iterator,None)
                if row is None:done=True;break
                length=len(BSON.encode(row))
                if length>=MAX_BSON:raise ValueError("Materialized document exceeds BSON size policy")
                batch.append(row);size+=length
            transform+=time.perf_counter()-before
            if batch:
                before=time.perf_counter();result=db[table].insert_many(batch,ordered=True)
                write+=time.perf_counter()-before
                if not result.acknowledged or len(result.inserted_ids)!=len(batch): raise ValueError("Import acknowledgement differs from planned writes")
                counts[table]+=len(batch);byte_counts[table]+=size
    return {"document_transformation_seconds":transform,"acknowledged_write_seconds":write,"physical_documents":counts,"logical_bson_bytes":byte_counts}


def create_indexes(db,layout,policy):
    if policy not in {"minimal","workload"}: raise ValueError("Unsupported index policy")
    before=time.perf_counter();definitions=[]
    if policy=="workload":
        for table,items in INDEXES[layout].items():
            for number,fields in enumerate(items):
                name=db[table].create_index(fields,name=f"workload_{number}")
                definitions.append({"collection":table,"name":name,"keys":fields})
    return {"seconds":time.perf_counter()-before,"secondary_indexes":definitions,"budget":0 if layout==CSV_LAYOUT else 3}


def verify_facts(db,layout,expected,destination,*,source_fields=None):
    connection=create_stage(destination)
    def typed(document,table):
        mapping = source_fields[table] if layout == CSV_LAYOUT else {f:f for f in FIELDS[table]}
        if layout == CSV_LAYOUT:
            if not isinstance(document.get('_id'),ObjectId): raise ValueError('CSV import _id must be a generated ObjectId')
            if set(document) != {'_id', *mapping.values()}: raise ValueError('CSV import fields differ from the source headers')
        row={field:document[mapping[field]] for field in FIELDS[table]}
        if any(type(value) is not (int if field in {'grade','credits'} else str) for field,value in row.items()):
            raise ValueError('Stored BSON business types differ from the canonical contract')
        return row
    try:
        for table in ("students","courses"):
            def roots():
                for document in db[table].find({},batch_size=100):
                    if layout != CSV_LAYOUT and document.get("_id")!=document.get(KEYS[table]): raise ValueError("Root key differs from logical identity")
                    yield typed(document,table)
            insert_stage(connection,table,roots())
        def enrollments():
            if layout in {"referenced", CSV_LAYOUT}:
                for document in db.enrollments.find({},batch_size=100):
                    if layout != CSV_LAYOUT and document.get("_id")!=document.get("enrollment_id"):raise ValueError("Enrollment key differs")
                    yield typed(document,'enrollments')
            else:
                axis="student" if layout=="student-embedded" else "course"
                for document in db[axis+"s"].find({},batch_size=100):
                    for child in document["enrollments"]:
                        if child[axis+"_id"]!=document["_id"]: raise ValueError("Embedded child is stored under an incorrect parent")
                        yield typed(child,'enrollments')
        insert_stage(connection,"enrollments",enrollments());connection.commit()
        actual=fact_digest(connection)
        if actual!=expected: raise ValueError("Database business facts differ from the full canonical source oracle")
        return actual
    except (sqlite3.IntegrityError, KeyError):
        raise ValueError('Stored records violate canonical keys, required fields or relationships') from None
    finally:
        connection.close()
        destination.unlink(missing_ok=True)


def verify_csv_structure(db):
    """No extra indexes, validators, views or collection options in the plain-import control."""
    for table in collections(CSV_LAYOUT):
        options = db[table].options()
        if options: raise ValueError('CSV import must use ordinary collections without validators or custom options')
        indexes = list(db[table].list_indexes())
        if len(indexes) != 1 or dict(indexes[0]['key']) != {'_id':1}:
            raise ValueError('CSV import must have only the default _id index')
    return {'identity_policy':'generated-objectid','secondary_indexes':0,'schema_validation':'none'}


def storage_stats(db,layout):
    result={}
    for table in collections(layout):
        stats=db.command("collStats",table,scale=1)
        result[table]={key:stats.get(key) for key in ("count","size","storageSize","totalIndexSize","nindexes")}
    return {"collections":result,"data_bytes":sum(s["size"] for s in result.values()),
        "allocated_storage_bytes":sum(s["storageSize"] for s in result.values()),"index_bytes":sum(s["totalIndexSize"] for s in result.values())}
