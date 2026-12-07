"""Reviewed, exact-key joins. This module never connects to MongoDB."""
from __future__ import annotations

import hashlib
from collections import defaultdict

from bson import BSON

from .engine import build_preview, convert, dumps, mongo_document, validator_for
from .models import FieldSpec, MergePlan, ReviewPlan, TargetSchema


def _fingerprint(value):
    return hashlib.sha256(dumps(value, sort_keys=True).encode()).hexdigest()


def _key(value):
    return type(value).__name__, value


def _source_id(entry):
    return _fingerprint({"source": entry["source"], "original": entry["original"]})[:24]


def build_merge_preview(datasets, plan: MergePlan):
    if not plan.reviewed:
        raise ValueError("Review the schemas, mappings, relationships, and snapshot behavior before previewing")
    by_id = {d.id: d for d in datasets}
    sources = {s.dataset_id: s for s in plan.sources}
    if plan.assembly == "append":
        if len(sources) != len(plan.sources) or plan.relationships or plan.main_dataset_id not in sources:
            raise ValueError("Append workflows require unique source roles and no relationships")
        if set(sources) & set(plan.ignored_datasets) or set(sources) | set(plan.ignored_datasets) != set(by_id):
            raise ValueError("Explicitly include or ignore every uploaded dataset")
        target = sources[plan.main_dataset_id].schema_
        if any(s.schema_.model_dump() != target.model_dump() for s in sources.values()):
            raise ValueError("Append source roles must share the same target schema and record key")
        result = build_preview([by_id[sid] for sid in sources], ReviewPlan(schema=target,
            mappings=[m for s in sources.values() for m in s.mappings], reviewed=True))
        result.update(mode="flat", merge_plan=plan.model_dump(by_alias=True),
            review_plan={"schema": target.model_dump(), "reviewed": True,
                "mappings": [m.model_dump() for source in sources.values() for m in source.mappings]})
        if plan.physical_layout:
            from .physical_layouts import materialize
            result = materialize(result, plan.physical_layout.model_dump())
        return result
    related = {r.dataset_id: r for r in plan.relationships}
    if len(sources) != len(plan.sources) or len(related) != len(plan.relationships):
        raise ValueError("Each dataset may have only one source plan and one relationship")
    if plan.main_dataset_id not in sources or plan.main_dataset_id in related:
        raise ValueError("Choose one main dataset; related datasets must be different")
    if set(sources) != {plan.main_dataset_id} | set(related):
        raise ValueError("Every included non-main dataset needs exactly one relationship")
    ignored = set(plan.ignored_datasets)
    if len(ignored) != len(plan.ignored_datasets) or ignored & set(sources) or set(sources) | ignored != set(by_id):
        raise ValueError("Explicitly include or ignore every uploaded dataset exactly once")
    main_schema = sources[plan.main_dataset_id].schema_
    if not main_schema.record_key:
        raise ValueError("Choose a required, non-nullable main record key")
    root_key = main_schema.record_key
    key_spec = next((f for f in main_schema.fields if f.name == root_key), None)
    if key_spec is None and main_schema.record_key_fields:
        key_spec = FieldSpec(name=root_key, type="string", required=True, nullable=False)
    targets = [r.target for r in plan.relationships]
    if len(targets) != len(set(targets)) or set(targets) & {f.name for f in main_schema.fields}:
        raise ValueError("Relationship destinations must be unique and must not overwrite main fields")
    if len({r.conflict_id for r in plan.resolutions}) != len(plan.resolutions):
        raise ValueError("Provide only one resolution per conflict")
    resolutions = {r.conflict_id: r for r in plan.resolutions}
    used_resolutions = set()
    schemas = {}
    output_fields = list(main_schema.fields)
    for sid, source in sources.items():
        schema = source.schema_.model_copy(deep=True)
        if sid in related:
            relation = related[sid]
            fields = {f.name: f for f in schema.fields}
            fk = fields.get(relation.foreign_key)
            if fk is None or fk.type != key_spec.type:
                raise ValueError("A relationship's foreign key must exist in its mapped schema and have the same type as the main key")
            fk.required, fk.nullable = True, False
            if relation.child_key:
                child_key = fields.get(relation.child_key)
                if relation.cardinality != "many" or relation.child_key == relation.foreign_key or child_key is None or child_key.type not in {"string", "integer"}:
                    raise ValueError("A child key must be a separate string or integer field in a many relationship")
                child_key.required, child_key.nullable = True, False
            payload_fields = [f for f in schema.fields if f.name != relation.foreign_key]
            if not payload_fields:
                raise ValueError("A related dataset needs at least one payload field besides its foreign key")
            if relation.cardinality == "one":
                output_fields.append(FieldSpec(name=relation.target, type="object", required=relation.required,
                                               nullable=False, fields=payload_fields))
            else:
                output_fields.append(FieldSpec(name=relation.target, type="array", required=True, nullable=False,
                                               min_items=1 if relation.required else 0,
                                               items=FieldSpec(name="item", type="object", nullable=False, fields=payload_fields)))
        # Individual conversion uses the v0.1 engine, without its first-wins key policy.
        schema.record_key = None
        schemas[sid] = schema
    output_schema = TargetSchema(fields=output_fields, record_key=root_key, record_key_fields=main_schema.record_key_fields)
    converted, rejected, duplicates, unmatched, conflicts = {}, [], [], [], []
    invalid_keys = defaultdict(set)
    for sid, source in sources.items():
        if any(m.dataset_id != sid for m in source.mappings):
            raise ValueError("Mappings in a source plan must belong to that dataset")
        review = ReviewPlan(schema=schemas[sid], mappings=source.mappings, reviewed=True)
        preview = build_preview([by_id[sid]], review, deduplicate_keys=False)
        converted[sid] = preview["accepted"]
        rejected.extend({**e, "stage": "source"} for e in preview["rejected"])
        join_field = root_key if sid == plan.main_dataset_id else related[sid].foreign_key
        join_source = next((m.source for m in source.mappings if m.target == join_field), None)
        if join_source is None and not sources[sid].schema_.record_key_fields:
            raise ValueError(f"Map a source field to join key {join_field}")
        join_spec = next((f for f in schemas[sid].fields if f.name == join_field), key_spec)
        raw_lookup = {(r.file_name, r.location): r for r in by_id[sid].records}
        for rejected_entry in preview["rejected"]:
            r = raw_lookup[(rejected_entry["source"]["file_name"], rejected_entry["source"]["location"])]
            try:
                value = r.values.get(join_source)
                if value is not None and str(value).strip():
                    invalid_keys[sid].add(_key(convert(value, join_spec)))
            except (ValueError, TypeError, OverflowError):
                pass
    root_groups = defaultdict(list)
    for entry in converted[plan.main_dataset_id]:
        root_groups[_key(entry["document"][root_key])].append(entry)
    known_keys = set(root_groups) | invalid_keys[plan.main_dataset_id]
    child_groups = {}
    for relation in plan.relationships:
        groups = defaultdict(list)
        for entry in converted[relation.dataset_id]:
            value = entry["document"][relation.foreign_key]
            if _key(value) not in known_keys:
                unmatched.append({**entry, "key": value, "target": relation.target,
                                  "reason": "No matching main record"})
            else:
                groups[_key(value)].append(entry)
        child_groups[relation.dataset_id] = groups

    def choose(entries, scope, key_value, path, policy):
        if policy == "drop_exact":
            unique = {}
            for entry in entries:
                signature = _fingerprint(entry["document"])
                if signature in unique:
                    duplicates.append({"source": entry["source"], "original": entry["original"], "key": key_value,
                                       "first_source": unique[signature]["source"], "target": path})
                else:
                    unique[signature] = entry
            entries = list(unique.values())
        if len(entries) == 1:
            return entries[0], None
        cid = _fingerprint({"scope": scope, "key": key_value, "path": path,
                            "candidates": [{"id": _source_id(e), "document": e["document"]} for e in entries]})[:32]
        resolution = resolutions.get(cid)
        selected = None
        if resolution:
            used_resolutions.add(cid)
            if resolution.source_id:
                selected = next((e for e in entries if _source_id(e) == resolution.source_id), None)
                if selected is None:
                    raise ValueError("A conflict resolution names an invalid candidate; review again")
        conflict = {"conflict_id": cid, "key": key_value, "target": path, "scope": scope,
                    "resolved": resolution is not None, "reject": bool(resolution and resolution.reject),
                    "selected_source_id": resolution.source_id if resolution else None,
                    "candidates": [{"source_id": _source_id(e), "source": e["source"],
                                    "document": e["document"], "original": e["original"]} for e in entries]}
        conflicts.append(conflict)
        return selected, conflict

    accepted = []
    for typed_key, candidates in root_groups.items():
        value = candidates[0]["document"][root_key]
        root, conflict = choose(candidates, "main", value, "$root", plan.main_duplicate_policy)
        errors = []
        if root is None:
            root = candidates[0]
            errors.append({"field": root_key, "code": "conflict", "message": "Main record conflict requires a choice or this document was explicitly rejected"})
        document = dict(root["document"])
        originals = [{"source": root["source"], "original": root["original"]}]
        transformations = [{**t, "source": root["source"]} for t in root["transformations"]]
        lineage = [{"target": t["target_field"], "source": root["source"], "source_field": t["source_field"]} for t in root["transformations"]]
        if typed_key in invalid_keys[plan.main_dataset_id]:
            errors.append({"field": root_key, "code": "invalid_main", "message": "Another main row with this key failed validation"})
        for relation in plan.relationships:
            entries = child_groups[relation.dataset_id].get(typed_key, [])
            chosen = []
            if typed_key in invalid_keys[relation.dataset_id]:
                errors.append({"field": relation.target, "code": "invalid_related", "message": "A matching related row failed validation; incomplete snapshots cannot be imported"})
            if entries:
                if relation.cardinality == "one":
                    entry, conflict = choose(entries, relation.dataset_id, value, relation.target, relation.duplicate_policy)
                    if entry:
                        chosen.append(entry)
                    else:
                        errors.append({"field": relation.target, "code": "conflict", "message": "Multiple related records require a choice or this document was explicitly rejected"})
                else:
                    groups = defaultdict(list)
                    for entry in entries:
                        payload = {k: v for k, v in entry["document"].items() if k != relation.foreign_key}
                        child_id = _key(payload[relation.child_key]) if relation.child_key else _fingerprint(payload)
                        groups[child_id].append(entry)
                    for group in groups.values():
                        entry, conflict = choose(group, relation.dataset_id, value, relation.target, relation.duplicate_policy)
                        if entry:
                            chosen.append(entry)
                        else:
                            errors.append({"field": relation.target, "code": "conflict", "message": "Repeated child records require a choice or this document was explicitly rejected"})
            payloads = []
            for i, entry in enumerate(chosen):
                payloads.append({k: v for k, v in entry["document"].items() if k != relation.foreign_key})
                originals.append({"source": entry["source"], "original": entry["original"]})
                prefix = relation.target + (f"[{i}]" if relation.cardinality == "many" else "")
                for t in entry["transformations"]:
                    target_path = prefix + (".$join" if t["target_field"] == relation.foreign_key else "." + t["target_field"])
                    transformations.append({**t, "target_field": target_path, "source": entry["source"]})
                    lineage.append({"target": target_path, "source": entry["source"], "source_field": t["source_field"]})
            if relation.cardinality == "many":
                document[relation.target] = payloads
            elif payloads:
                document[relation.target] = payloads[0]
            if relation.required and not chosen:
                errors.append({"field": relation.target, "code": "required_relationship", "message": "A required relationship has no valid selected records"})
        # Check nested required fields, array item types, and BSON size after assembly.
        for field in output_schema.fields:
            if field.name in document:
                try:
                    if document[field.name] is None:
                        if not field.nullable:
                            raise ValueError("Null is not allowed")
                    else:
                        document[field.name] = convert(document[field.name], field)
                except (ValueError, TypeError, OverflowError) as error:
                    errors.append({"field": field.name, "code": "nested_validation", "message": str(error)})
        entry = {"source": root["source"], "original": {"records": originals}, "document": document,
                 "transformations": transformations, "lineage": lineage}
        if not errors:
            try:
                if len(BSON.encode(mongo_document(entry))) > 15 * 1024 * 1024:
                    raise ValueError("Document plus provenance exceeds 15 MiB")
            except (ValueError, TypeError, OverflowError) as error:
                errors.append({"field": "*", "code": "document_size", "message": str(error)})
        if errors:
            rejected.append({**entry, "stage": "assembly", "errors": errors})
        else:
            accepted.append(entry)
    if set(resolutions) != used_resolutions:
        raise ValueError("A conflict resolution is stale or unknown; clear resolutions and review again")
    unresolved = sum(not c["resolved"] for c in conflicts)
    result = {"mode": "merge", "summary": {"total": sum(len(d.records) for d in datasets),
            "main_records": len(by_id[plan.main_dataset_id].records), "accepted": len(accepted),
            "rejected": len(rejected), "duplicates": len(duplicates), "unmatched": len(unmatched),
            "conflicts": len(conflicts), "unresolved_conflicts": unresolved,
            "attached_records": sum(len(e["original"]["records"]) - 1 for e in accepted),
            "ignored_records": sum(len(by_id[sid].records) for sid in ignored)},
            "accepted": accepted, "rejected": rejected, "duplicates": duplicates, "unmatched": unmatched,
            "conflicts": conflicts, "schema": output_schema.model_dump(), "validator": validator_for(output_schema),
            "snapshot_fields": targets, "merge_plan": plan.model_dump(by_alias=True)}

    if plan.physical_layout:
        from .physical_layouts import materialize
        result = materialize(result, plan.physical_layout.model_dump())
    return result
