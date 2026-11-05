"""In-memory MongoDB contract double; not a live MongoDB implementation."""
from copy import deepcopy
from types import SimpleNamespace

from bson import ObjectId
from pymongo import InsertOne
from pymongo.errors import BulkWriteError,OperationFailure
from schema_support import aggregate
from unique_support import aggregate as unique_aggregate


class Cursor:
    def __init__(self, documents):self.documents=documents
    def __enter__(self):return iter(self.documents)
    def __exit__(self,*args):pass


class ReviewCollection:
    name="students_v03"
    def __init__(self,documents=(),exists=True):
        self.documents=deepcopy(list(documents));self.exists=exists;self.database=self;self.writes=[];self.indexes=[];self.creates=[];self.before_bulk=None
        self.validator={};self.validation_level="strict";self.validation_action="error";self.collation={};self.collection_uuid=ObjectId();self.reads=[]
        self.metadata_available=True;self.aggregation_available=True
        self.index_metadata_available=True
        self.index_specs=[{"name":"_id_","key":{"_id":1}}, {"name":"student_id_1","key":{"student_id":1},"unique":True}] if exists else []
        for document in self.documents:document.setdefault("_id",ObjectId())
    def with_options(self,**kwargs):
        self.reads.append(("options",kwargs));return self
    def list_collections(self,**kwargs):
        self.reads.append(("metadata",kwargs))
        if not self.metadata_available:raise OperationFailure("private server text",code=13)
        return Cursor([{"name":self.name,"type":"collection","info":{"uuid":self.collection_uuid},"options":{
            "validator":deepcopy(self.validator),"validationLevel":self.validation_level,"validationAction":self.validation_action,"collation":deepcopy(self.collation)}}] if self.exists else [])
    def aggregate(self,pipeline,**kwargs):
        self.reads.append(("aggregate",deepcopy(pipeline),kwargs))
        if not self.aggregation_available:raise OperationFailure("private server text",code=40324)
        if "$documents" in pipeline[0]:
            assert set(pipeline[0]["$documents"])=={"$literal"}
            rows=deepcopy(pipeline[0]["$documents"]["$literal"]);stages=pipeline[1:]
            return Cursor(unique_aggregate(rows,stages) if stages and "$group" in stages[0] else aggregate(rows,stages))
        return Cursor(unique_aggregate(deepcopy(self.documents),pipeline))
    def list_indexes(self):
        self.reads.append(("indexes",))
        if not self.index_metadata_available:raise OperationFailure("private server text",code=13)
        return Cursor(deepcopy(self.index_specs))
    def find(self,query,projection=None,**kwargs):
        key=next(iter(query));values=query[key]["$in"]
        self.reads.append(("find",query,projection))
        return Cursor([deepcopy({k:v for k,v in d.items() if projection is None or projection.get(k)}) for d in self.documents if d.get(key) in values])
    def list_collection_names(self):return [self.name] if self.exists else []
    def create_collection(self,name,**kwargs):self.exists=True;self.creates.append(kwargs);self.validator=deepcopy(kwargs.get("validator",{}))
    def create_index(self,*args,**kwargs):self.indexes.append((args,kwargs))
    def bulk_write(self,operations,ordered):
        assert ordered is False
        if self.before_bulk:
            action=self.before_bulk;self.before_bulk=None;action(self)
        counts={"nInserted":0,"nMatched":0,"nModified":0};errors=[]
        for i,operation in enumerate(operations):
            self.writes.append(operation)
            if isinstance(operation,InsertOne):
                document=deepcopy(operation._doc)
                if any(d["student_id"]==document["student_id"] for d in self.documents):
                    errors.append({"index":i,"code":11000,"errmsg":"private driver text"});continue
                document.setdefault("_id",ObjectId());self.documents.append(document);counts["nInserted"]+=1
            else:
                assert operation._upsert is False
                match=next((d for d in self.documents if d["_id"]==operation._filter["_id"] and
                            (d==operation._filter["$expr"]["$eq"][1]["$literal"] if "$expr" in operation._filter else all(self._matches(d,c) for c in operation._filter["$and"]))),None)
                if match is None:continue
                counts["nMatched"]+=1;before=deepcopy(match);match.update(deepcopy(operation._doc["$set"]))
                for field in operation._doc.get("$unset",{}):match.pop(field,None)
                counts["nModified"]+=before!=match
        if errors:raise BulkWriteError({**counts,"writeErrors":errors,"writeConcernErrors":[]})
        return SimpleNamespace(inserted_count=counts["nInserted"],matched_count=counts["nMatched"],modified_count=counts["nModified"])
    @staticmethod
    def _matches(document,condition):
        field,rule=next(iter(condition.items()))
        if field=="$expr":
            name,literal=rule["$eq"]
            return document.get(name[1:])==literal["$literal"]
        return (field in document)==rule["$exists"]
