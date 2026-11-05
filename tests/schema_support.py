"""Small aggregation/schema contract double, never used by application code.

This supports our synthetic fixtures. It does not establish real MongoDB
semantics; the opt-in native preflight integration tests do that.
"""
from datetime import datetime
import re

from bson import ObjectId,Int64


def matches_schema(value,schema):
    def kind(name):
        return {"object":isinstance(value,dict),"array":isinstance(value,list),"string":isinstance(value,str),
                "bool":isinstance(value,bool),"date":isinstance(value,datetime),"objectId":isinstance(value,ObjectId),
                "null":value is None,"int":type(value) is int and -(2**31)<=value<2**31,
                "long":isinstance(value,Int64) or type(value) is int and not -(2**31)<=value<2**31,
                "double":isinstance(value,float),"number":isinstance(value,(float,int)) and not isinstance(value,bool)}.get(name,False)
    kinds=schema.get("bsonType",schema.get("type"))
    if kinds is not None and not any(kind(name) for name in ([kinds] if isinstance(kinds,str) else kinds)):return False
    if "enum" in schema and value not in schema["enum"]:return False
    if "allOf" in schema and not all(matches_schema(value,s) for s in schema["allOf"]):return False
    if "anyOf" in schema and not any(matches_schema(value,s) for s in schema["anyOf"]):return False
    if "oneOf" in schema and sum(matches_schema(value,s) for s in schema["oneOf"])!=1:return False
    if "not" in schema and matches_schema(value,schema["not"]):return False
    if isinstance(value,dict):
        if any(field not in value for field in schema.get("required",[])):return False
        properties=schema.get("properties",{})
        if any(field in value and not matches_schema(value[field],spec) for field,spec in properties.items()):return False
        patterns=schema.get("patternProperties",{})
        for field,item in value.items():
            matched=[spec for pattern,spec in patterns.items() if re.search(pattern,field)]
            if any(not matches_schema(item,spec) for spec in matched):return False
            if schema.get("additionalProperties") is False and field not in properties and not matched:return False
    if isinstance(value,(int,float)) and not isinstance(value,bool):
        if "minimum" in schema and (value<schema["minimum"] or schema.get("exclusiveMinimum") and value==schema["minimum"]):return False
        if "maximum" in schema and (value>schema["maximum"] or schema.get("exclusiveMaximum") and value==schema["maximum"]):return False
    if isinstance(value,str):
        if "minLength" in schema and len(value)<schema["minLength"]:return False
        if "maxLength" in schema and len(value)>schema["maxLength"]:return False
        if "pattern" in schema and re.search(schema["pattern"],value) is None:return False
    if isinstance(value,list):
        if "minItems" in schema and len(value)<schema["minItems"]:return False
        if "maxItems" in schema and len(value)>schema["maxItems"]:return False
        if isinstance(schema.get("items"),dict) and any(not matches_schema(item,schema["items"]) for item in value):return False
        if schema.get("uniqueItems") and any(item in value[:i] for i,item in enumerate(value)):return False
    return True


def aggregate(documents,stages):
    rows=documents
    for stage in stages:
        if "$match" in stage:
            schemas=stage["$match"]["$nor"]
            rows=[row for row in rows if not any(matches_schema(row,item["$jsonSchema"]) for item in schemas)]
        elif "$project" in stage:
            assert stage["$project"]=={"_id":1}
            rows=[{"_id":row["_id"]} for row in rows]
        elif "$facet" in stage:rows=[{name:aggregate(rows,sub) for name,sub in stage["$facet"].items()}]
        else:raise AssertionError("Unexpected aggregation stage")
    return rows
