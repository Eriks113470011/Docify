"""Small diagnostic schemas; MongoDB, not Python, evaluates each probe."""
from copy import deepcopy

from .write_errors import FIELD, validation_issues

MAX_PROBES=64


def _at_path(path,schema):
    for field in reversed(path):schema={"properties":{field:schema}}
    return schema


def schema_probes(schema):
    probes=[]

    def add(path,fragment,rule,spec=None,missing=None):
        if len(probes)>=MAX_PROBES:return
        leaf={"operatorName":rule,"specifiedAs":spec if spec is not None else fragment}
        if missing is not None:leaf["missingProperties"]=[missing]
        details=leaf
        for field in reversed(path):details={"propertiesNotSatisfied":[{"propertyName":field,"details":[details]}]}
        probes.append({"schema":_at_path(path,fragment),"details":details})

    def walk(node,path=(),depth=0):
        if not isinstance(node,dict) or depth>8 or len(probes)>=MAX_PROBES:return
        required=node.get("required",[])
        if isinstance(required,list):
            for field in required[:500]:
                if isinstance(field,str) and FIELD.fullmatch(field):add(path,{"required":[field]},"required",missing=field)
        for rule in ("bsonType","type","enum","pattern","minLength","maxLength","minItems","maxItems","uniqueItems"):
            if rule in node:add(path,{rule:deepcopy(node[rule])},rule)
        for rule,exclusive in (("minimum","exclusiveMinimum"),("maximum","exclusiveMaximum")):
            if rule in node:
                fragment={rule:node[rule]}
                if node.get(exclusive) is True:
                    fragment[exclusive]=True;add(path,fragment,exclusive,{exclusive:node[rule]})
                else:add(path,fragment,rule)
        properties=node.get("properties",{})
        if node.get("additionalProperties") is False:
            fragment={"additionalProperties":False,"properties":{name:{} for name in properties} if isinstance(properties,dict) else {}}
            if isinstance(node.get("patternProperties"),dict):fragment["patternProperties"]={pattern:{} for pattern in node["patternProperties"]}
            add(path,fragment,"additionalProperties")
        if isinstance(properties,dict):
            for name,child in properties.items():
                if isinstance(name,str) and FIELD.fullmatch(name):walk(child,(*path,name),depth+1)
        # Array items and logical alternatives are checked by the full validator.
        # Flattening them into independent rules could give misleading explanations.
    walk(schema)
    return probes


def explain_probe(probe,entry):
    return validation_issues({"errInfo":{"details":probe["details"]}},entry["document"])
