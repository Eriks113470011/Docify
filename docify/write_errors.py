"""Bounded, allowlisted explanations of MongoDB write errors.

Never echo errmsg, reason, descriptions, failingDocumentId, raw operations, or
server-supplied consideredValue. Displayed values come from our reviewed input.
"""
from __future__ import annotations

import math
import re
from datetime import datetime

from .engine import extended

TYPES={"double","string","object","array","binData","undefined","objectId","bool","date","null",
       "regex","dbPointer","javascript","symbol","javascriptWithScope","int","timestamp","long","decimal","minKey","maxKey","number"}
FIELD=re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]{0,63}$")
MISSING=object()


def _value(document, path):
    value=document
    for part in path:
        if isinstance(value,dict):value=value.get(part,MISSING)
        elif isinstance(value,list) and isinstance(part,int) and 0<=part<len(value):value=value[part]
        else:return MISSING
    return value


def _type(value):
    if value is MISSING:return "unavailable"
    if value is None:return "null"
    if isinstance(value,bool):return "bool"
    if isinstance(value,int):return "int" if -(2**31)<=value<2**31 else "long"
    if isinstance(value,float):return "double"
    if isinstance(value,datetime):return "date"
    if isinstance(value,str):return "string"
    if isinstance(value,list):return "array"
    if isinstance(value,dict):return "object"
    return "unavailable"


def validation_issues(error, document):
    info=error.get("errInfo")
    if not isinstance(info,dict):return []
    issues=[];visited=0

    def add(path,rule,expected,node,missing=False):
        if len(issues)>=40:return
        value=_value(document,path) if path else MISSING
        available=value is not MISSING
        received_type=node.get("consideredType")
        issue={"field":".".join(map(str,path)) or "(document)","rule":rule,"expected":expected,
               "received_type":"missing" if missing else received_type if isinstance(received_type,str) and received_type in TYPES else _type(value),
               "value_available":available}
        if available:
            rendered=extended(value)
            if isinstance(rendered,str) and len(rendered)>240:
                issue["received_value"]=rendered[:240];issue["value_truncated"]=True
            elif isinstance(value,(dict,list)):
                issue["value_available"]=False
            else:issue["received_value"]=rendered
        if issue not in issues:issues.append(issue)

    def walk(node,path=(),depth=0):
        nonlocal visited
        visited+=1
        if visited>500 or depth>16 or len(issues)>=40:return
        if isinstance(node,list):
            for child in node[:100]:walk(child,path,depth+1)
            return
        if not isinstance(node,dict):return
        rule=node.get("operatorName")
        if not isinstance(rule,str):rule=None
        spec=node.get("specifiedAs") if isinstance(node.get("specifiedAs"),dict) else {}
        if rule=="required":
            missing=node.get("missingProperties",[])
            if isinstance(missing,list):
                for field in missing[:40]:
                    if isinstance(field,str) and FIELD.fullmatch(field):add((*path,field),rule,"field is required",node,missing=True)
        elif rule in {"bsonType","type"}:
            expected=spec.get(rule)
            expected=[expected] if isinstance(expected,str) else expected
            if isinstance(expected,list):
                names=[name for name in expected[:20] if isinstance(name,str) and name in TYPES]
                if names:add(path,rule," or ".join(names),node)
        elif rule in {"minimum","maximum","exclusiveMinimum","exclusiveMaximum","minLength","maxLength","minItems","maxItems"}:
            bound=spec.get(rule)
            if isinstance(bound,(int,float)) and not isinstance(bound,bool) and abs(bound)<=1e308 and math.isfinite(bound):add(path,rule,f"{rule}: {bound}",node)
        elif rule in {"enum","pattern","additionalProperties","uniqueItems"}:
            messages={"enum":"one of the collection's allowed values","pattern":"matches the collection's pattern",
                      "additionalProperties":"no fields outside the collection's schema","uniqueItems":"array items are unique"}
            add(path,rule,messages[rule],node)
        properties=node.get("propertiesNotSatisfied",[])
        if isinstance(properties,list):
            for prop in properties[:100]:
                if isinstance(prop,dict) and isinstance(prop.get("propertyName"),str) and FIELD.fullmatch(prop["propertyName"]):
                    walk(prop.get("details"),(*path,prop["propertyName"]),depth+1)
        items=node.get("itemsNotSatisfied",[])
        if isinstance(items,list):
            for item in items[:100]:
                if isinstance(item,dict) and type(item.get("index")) is int and 0<=item["index"]<=25000:
                    walk(item.get("details"),(*path,item["index"]),depth+1)
        for key in ("details","schemaRulesNotSatisfied","schemasNotSatisfied","clausesNotSatisfied"):
            if key in node:walk(node[key],path,depth+1)
    walk(info.get("details"))
    return issues


def write_failure(error, entry, key):
    code=error.get("code")
    code=code if type(code) is int else None
    messages={121:"The destination validator rejected this document",11000:"A unique index rejected this document",
              13:"MongoDB denied permission for this write"}
    issues=validation_issues(error,entry["document"]) if code==121 else []
    return {"key":entry["document"].get(key),"source":entry["source"],"code":code,
            "message":messages.get(code,"MongoDB rejected this write; compare again and inspect the destination rules"),
            "issues":issues,"details_available":bool(issues),"document":extended(entry["document"])}
