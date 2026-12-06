"""Synthetic aggregation fixtures only; live tests establish MongoDB behavior."""
from datetime import datetime
from bson import ObjectId

MISSING = object()


def equal(left, right):
    if left is MISSING: left = None
    if right is MISSING: right = None
    if isinstance(left, bool) != isinstance(right, bool): return False
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(equal(left[k], right[k]) for k in left)
    return left == right


def expression(spec, row):
    if isinstance(spec, str) and spec.startswith("$"): return row.get(spec[1:], MISSING)
    if not isinstance(spec, dict): return spec
    if "$ifNull" in spec:
        value = expression(spec["$ifNull"][0], row)
        return expression(spec["$ifNull"][1], row) if value is MISSING or value is None else value
    if "$type" in spec:
        value = expression(spec["$type"], row)
        if value is MISSING: return "missing"
        if value is None: return "null"
        for kind, name in [(bool,"bool"),(str,"string"),(int,"int"),(float,"double"),(list,"array"),(dict,"object"),(datetime,"date"),(ObjectId,"objectId")]:
            if isinstance(value, kind): return name
        return "unsupported"
    if "$in" in spec:
        return expression(spec["$in"][0], row) in spec["$in"][1]
    if "$not" in spec: return not expression(spec["$not"][0], row)
    return {k: expression(v, row) for k, v in spec.items()}


def matches(row, query):
    for field, spec in query.items():
        if field == "$and":
            if not all(matches(row, q) for q in spec): return False
        elif field == "$or":
            if not any(matches(row, q) for q in spec): return False
        elif field == "$expr":
            if not expression(spec, row): return False
        else:
            value = row.get(field, MISSING)
            for op, expected in spec.items():
                if op == "$eq":
                    if not (equal(value, expected) or isinstance(value, list) and any(equal(x, expected) for x in value)): return False
                elif op == "$ne":
                    if equal(value, expected): return False
                elif op == "$gt":
                    if value is MISSING or value <= expected: return False
                elif op == "$exists":
                    if (field in row) != expected: return False
                else: raise AssertionError(op)
    return True


def aggregate(rows, stages):
    for stage in stages:
        if "$match" in stage: rows = [r for r in rows if matches(r, stage["$match"])]
        elif "$group" in stage:
            spec = stage["$group"]; groups = []
            for row in rows:
                key = expression(spec["_id"], row)
                group = next((g for g in groups if equal(g["_id"], key)), None)
                if group is None:
                    group = {"_id": key, "count": 0}
                    if "rows" in spec: group["rows"] = []
                    groups.append(group)
                group["count"] += 1
                if "rows" in group: group["rows"].append(row["_id"])
            rows = groups
        elif "$limit" in stage: rows = rows[:stage["$limit"]]
        elif "$project" in stage:
            rows = [{k: v for k, v in r.items() if stage["$project"].get(k, k == "_id")} for r in rows]
        elif "$facet" in stage:
            rows = [{key: aggregate(rows, pipeline) for key, pipeline in stage["$facet"].items()}]
        else: raise AssertionError(stage)
    return rows
