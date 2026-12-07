"""Reviewable record identity from full converted uploads, before layout timing.

Unique values are evidence, not proof of business identity. Never invent row IDs
or add arbitrary price/value fields to make contradictory records look unique.
"""
from copy import deepcopy
from itertools import combinations

from .comparison import fingerprint
from .engine import build_preview
from .models import ReviewPlan, TargetSchema
from .record_keys import composite_key


def has_key_conflicts(preview):
    return any(issue.get("code") == "duplicate_conflict" for row in preview.get("rejected", []) for issue in row.get("errors", []))


def _qualifier(field):
    name = field.name
    words = set(name.split("_"))
    if words & {"birth", "dob", "birthday", "price", "amount", "volume", "quantity", "count", "index"}:
        return 0
    if field.type == "date":
        return 100 if name in {"date", "timestamp", "observed_at", "recorded_at", "event_time"} else 80
    if field.type in {"string", "integer"} and (name.endswith(("_id", "_key", "_code")) or name in {"id", "key", "identifier"}):
        return 60
    return 0


def _plan_and_data(datasets, source):
    raw = source.get("review_plan")
    if raw is None:
        return None, None
    plan = ReviewPlan.model_validate(raw)
    used = {m.dataset_id for m in plan.mappings}
    included = [d for d in datasets if d.id in used]
    if not included:
        return None, None
    return plan, included


def prepare_identity(datasets, source, group_fields):
    """Rebuild from original uploads; a filtered preview is never the input truth."""
    source = deepcopy(source)
    current = source["schema"].get("record_key_fields") or ([source["schema"]["record_key"]] if source["schema"].get("record_key") else [])
    needs_identity = not current or has_key_conflicts(source)
    base_report = {"changed": False, "previous_fields": current, "selected_fields": current,
        "source_records": source["summary"]["total"], "logical_records": len(source["accepted"]),
        "rejected_records": len(source["rejected"]), "exact_duplicates": len(source["duplicates"])}
    if not needs_identity:
        return source, base_report
    if source.get("mode") == "merge":
        raise ValueError("Resolve the main/related record identity conflicts before layout measurement; grouping cannot resolve conflicting relationship records")
    plan, included = _plan_and_data(datasets, source)
    if plan is None:
        raise ValueError("Revalidate the original uploaded files before measuring; the filtered preview cannot establish complete record identity")
    if plan.schema_.record_key_fields and has_key_conflicts(source):
        raise ValueError("Conflicting records share the selected composite identity. Review these conflicts; layout measurement will not invent new keys or benchmark only the surviving rows")
    converted = build_preview(included, plan, deduplicate_keys=False)
    rows = converted["accepted"]
    if not rows:
        raise ValueError("No valid converted records remain; fix conversion errors before measuring layouts")
    fields = {f.name: f for f in plan.schema_.fields}
    anchors = list(dict.fromkeys(current + group_fields))
    if not anchors or any(f not in fields or fields[f].type not in {"string", "integer", "date"} for f in anchors):
        raise ValueError("Select a grouping/identity field with string, integer or date values before measuring")
    if len(anchors) > 8:
        raise ValueError("Record identity supports at most eight fields")
    extras = sorted((f for f in fields.values() if f.name not in anchors and _qualifier(f)), key=lambda f: (-_qualifier(f), f.name))[:12]
    # Typed field signatures are computed once; test at most 79 bounded candidates.
    signatures = {}
    for name in anchors + [f.name for f in extras]:
        try:
            signatures[name] = [composite_key(e["document"], [name]) for e in rows]
        except ValueError:
            signatures[name] = None
    business = [fingerprint(e["document"]) for e in rows]

    def valid(names):
        if any(signatures.get(f) is None for f in names):
            return False
        seen = {}
        for i, value in enumerate(business):
            identity = tuple(signatures[f][i] for f in names)
            if identity in seen and seen[identity] != value:
                return False
            seen[identity] = value
        return True

    candidates = []
    if len(anchors) >= 2 or not current and len(anchors) == 1 and fields[anchors[0]].type in {"string", "integer"}:
        candidates.append(anchors)
    for width in (1, 2):
        if len(anchors) + width > 8:
            continue
        candidates.extend(anchors + [f.name for f in added] for added in combinations(extras, width))
    chosen = next((names for names in candidates if valid(names)), None)
    if chosen is None:
        raise ValueError("No complete, consistent record identity was found. Review the key fields and genuine duplicate conflicts; measurement will not discard them or add arbitrary value fields to force uniqueness")
    updated = plan.model_dump(by_alias=True)
    updated["schema"].update(record_key="docify_key" if len(chosen) > 1 else chosen[0], record_key_fields=chosen if len(chosen) > 1 else [])
    for field in updated["schema"]["fields"]:
        if field["name"] in chosen:
            field.update(required=True, nullable=False)
    new_plan = ReviewPlan.model_validate(updated)
    rebuilt = build_preview(included, new_plan)
    if has_key_conflicts(rebuilt) or len(rebuilt["accepted"]) + len(rebuilt["duplicates"]) != len(rows):
        raise ValueError("Record identity did not preserve all valid converted rows; review the key before measuring")
    for name in ("mode", "matching"):
        if name in source:
            rebuilt[name] = source[name]
    rebuilt["review_plan"] = new_plan.model_dump(by_alias=True)
    if source.get("merge_plan"):
        saved = deepcopy(source["merge_plan"])
        saved.pop("physical_layout", None)
        for role in saved["sources"]:
            role["schema"] = new_plan.schema_.model_dump()
        rebuilt["merge_plan"] = saved
    report = {**base_report, "changed": True, "selected_fields": chosen,
        "logical_records": len(rebuilt["accepted"]), "rejected_records": len(rebuilt["rejected"]),
        "exact_duplicates": len(rebuilt["duplicates"]), "recovered_records": len(rebuilt["accepted"]) - len(source["accepted"]),
        "note": "Identity was rebuilt from every original uploaded row. Review the selected key fields and complete logical-record count before approving an import. Uniqueness alone does not prove business identity."}
    rebuilt["identity_review"] = report
    return rebuilt, report
