"""A shared bounded rule planner; layouts are never assigned by model name."""
from __future__ import annotations

from bson import BSON

from .matching_model import digest
from .workload_data import stage_rows

LAYOUTS = ("referenced", "student-embedded", "course-embedded")
CSV_LAYOUT = "csv-import"
PHYSICAL_LAYOUTS = (*LAYOUTS, CSV_LAYOUT)
QUERY_NAMES = ("student_lookup", "transcript", "roster", "term_summary", "grade_update", "enrollment_insert")
WORKLOADS = {
    "student-read": dict(zip(QUERY_NAMES, (20,60,5,5,5,5))),
    "course-read": dict(zip(QUERY_NAMES, (20,5,60,5,5,5))),
    "write-heavy": dict(zip(QUERY_NAMES, (5,5,5,5,40,40))),
}
MAX_BSON = 16 * 1024 * 1024
INDEXES = {
    "referenced": {"enrollments": [[("student_id",1),("enrollment_id",1)], [("course_id",1),("enrollment_id",1)], [("term",1),("course_id",1)]]},
    "student-embedded": {"students": [[("enrollments.course_id",1)], [("enrollments.term",1)]]},
    "course-embedded": {"courses": [[("enrollments.student_id",1)], [("enrollments.term",1)]]},
}


def describe_stage(connection, *, max_children=10_000):
    counts = {name: connection.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0] for name in ("students","courses","enrollments")}
    children = {axis: connection.execute(f"SELECT COALESCE(MAX(n),0) FROM (SELECT COUNT(*) n FROM enrollments GROUP BY {axis}_id)").fetchone()[0] for axis in ("student","course")}
    largest_child = max(len(BSON.encode(row)) for row in stage_rows(connection,"enrollments"))
    root_bytes = {axis: max(len(BSON.encode(row)) for row in stage_rows(connection,axis+"s")) for axis in ("student","course")}
    eligible, reasons, estimates = {"referenced": True}, {"referenced": "No embedded-array growth"}, {}
    for axis in ("student","course"):
        layout = axis + "-embedded"
        estimate = root_bytes[axis] + 64 + children[axis] * (largest_child + 16)
        estimates[layout] = estimate
        eligible[layout] = children[axis] <= max_children and estimate < MAX_BSON * .8
        reasons[layout] = "Within declared array/document budget" if eligible[layout] else "Exceeds declared child-count or conservative BSON-size budget"
    return {"counts": counts, "maximum_children": children, "estimated_maximum_document_bytes": estimates,
        "max_children_policy": max_children, "eligible": eligible, "eligibility_reasons": reasons}


def design_for(layout, *, workload, profile, indexes="workload", source_fields=None):
    if layout not in PHYSICAL_LAYOUTS or workload not in WORKLOADS or indexes not in {"minimal","workload"}:
        raise ValueError("Unsupported layout, workload or index policy")
    if layout == CSV_LAYOUT:
        from .workload_data import FIELDS
        if indexes != "minimal" or not isinstance(source_fields, dict) or set(source_fields) != set(FIELDS):
            raise ValueError("CSV imports require source field names and only the default _id index")
        for table, fields in FIELDS.items():
            mapping = source_fields[table]
            if not isinstance(mapping, dict) or set(mapping) != set(fields) or len(set(mapping.values())) != len(fields):
                raise ValueError("Invalid CSV field contract")
            if any(not isinstance(v, str) or not v or '.' in v or v.startswith('$') or v == '_id' for v in mapping.values()):
                raise ValueError("Unsupported CSV field name")
        definition = {"layout": layout, "indexes": indexes, "secondary_indexes": {}, "source_fields": source_fields,
            "identity_policy": "generated-objectid", "schema_validation": "none", "workload": workload,
            "workload_weights": WORKLOADS[workload], "eligible": True, "eligibility_reason": "Separate CSV collections; no embedding",
            "profile": profile, "secondary_index_budget": 0, "planner": "declared-csv-import-control-v1"}
        physical = {k: definition[k] for k in ("layout", "secondary_indexes", "source_fields", "identity_policy", "schema_validation")}
        return {**definition, "physical_design_sha256": digest(physical)}
    secondary={table:[[list(field) for field in index] for index in items] for table,items in INDEXES[layout].items()} if indexes=="workload" else {}
    definition = {"layout": layout, "indexes": indexes, "secondary_indexes": secondary,
        "workload": workload, "workload_weights": WORKLOADS[workload], "eligible": profile["eligible"][layout],
        "eligibility_reason": profile["eligibility_reasons"][layout], "profile": profile,
        "secondary_index_budget": 3, "planner": "shared-workload-rules-v1"}
    physical = {"layout": layout, "indexes": definition["secondary_indexes"]}
    return {**definition, "physical_design_sha256": digest(physical)}


def choose_design(profile, workload):
    weights = WORKLOADS[workload]
    writes = weights["grade_update"] + weights["enrollment_insert"]
    if writes >= 40:
        layout, reason = "referenced", "Write-heavy policy favors independent enrollment documents"
    else:
        layout = "student-embedded" if weights["transcript"] >= weights["roster"] else "course-embedded"
        reason = "Dominant transcript workload" if layout == "student-embedded" else "Dominant roster workload"
        if not profile["eligible"][layout]:
            layout, reason = "referenced", "Preferred embedded design exceeds declared size/cardinality budget"
    return {**design_for(layout, workload=workload, profile=profile), "selection_reason": reason,
        "selection_scope": "Same workload/cardinality rules for all five matchers. No test latency, mapping truth or model name selects a layout; this policy is not a trained database-design model."}
