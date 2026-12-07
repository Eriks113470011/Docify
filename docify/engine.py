from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import date, datetime, timezone
from decimal import Decimal

from .inference import FALSE, TRUE, missing
from .models import Dataset, FieldSpec, ReviewPlan, TargetSchema


def json_default(value):
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    raise TypeError(f"Cannot serialize {type(value).__name__}")


def dumps(value, **kwargs):
    return json.dumps(value, default=json_default, ensure_ascii=False, allow_nan=False, **kwargs)


def extended(value):
    """MongoDB Extended JSON for native BSON dates in downloadable documents."""
    if isinstance(value, datetime):
        return {"$date": value.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")}
    if isinstance(value, dict):
        return {key: extended(item) for key, item in value.items()}
    if isinstance(value, list):
        return [extended(item) for item in value]
    return value


def convert(value, field: FieldSpec):
    kind = field.type
    if kind == "string":
        if isinstance(value, (dict, list)):
            raise ValueError("Object or array cannot be silently stringified")
        if isinstance(value, (date, datetime)):
            result = value.isoformat()
        else:
            result = ("true" if value else "false") if isinstance(value, bool) else str(value).strip()
    elif kind == "integer":
        if isinstance(value, bool) or not re.fullmatch(r"[+-]?\d+", str(value).strip()):
            raise ValueError("Expected an integer without decimals")
        if isinstance(value, str) and re.fullmatch(r"[+-]?0\d+", value.strip()):
            raise ValueError("Leading-zero values cannot be converted to numbers; use a string field")
        result = int(value)
        if not -(2**63) <= result < 2**63:
            raise ValueError("Integer exceeds BSON signed 64-bit range")
    elif kind == "number":
        if isinstance(value, bool) or isinstance(value, (dict, list, date)):
            raise ValueError("Expected a finite number")
        if isinstance(value, str) and re.fullmatch(r"[+-]?0\d+(?:\.\d+)?", value.strip()):
            raise ValueError("Leading-zero values cannot be converted to numbers; use a string field")
        result = float(value)
        if not math.isfinite(result):
            raise ValueError("Expected a finite number")
        if isinstance(value, (int, str)) and Decimal(str(value).strip()) != Decimal(str(result)):
            raise ValueError("Converting this value to a floating point number would lose precision")
    elif kind == "boolean":
        if isinstance(value, bool):
            result = value
        elif isinstance(value, (str, int)) and str(value).strip().lower() in TRUE | FALSE:
            result = str(value).strip().lower() in TRUE
        else:
            raise ValueError("Expected true/false, yes/no, y/n, or 1/0")
    elif kind == "date":
        if isinstance(value, datetime):
            result = value
        elif isinstance(value, date):
            result = datetime.combine(value, datetime.min.time())
        elif isinstance(value, str):
            text = value.strip()
            if re.match(r"^\d{4}-\d{2}-\d{2}(?:$|T| )", text):
                result = datetime.fromisoformat(text.replace("Z", "+00:00"))
            elif field.date_format in {"mdy", "dmy"}:
                result = datetime.strptime(text.replace("-", "/"), "%m/%d/%Y" if field.date_format == "mdy" else "%d/%m/%Y")
            else:
                raise ValueError("Non-ISO date requires an explicit mdy or dmy setting")
        else:
            raise ValueError("Expected a date")
        result = result.replace(tzinfo=timezone.utc) if result.tzinfo is None else result.astimezone(timezone.utc)
    elif kind == "object":
        if not isinstance(value, dict):
            raise ValueError("Expected a JSON object")
        result = value
    elif kind == "array":
        if not isinstance(value, list):
            raise ValueError("Expected a JSON array")
        result = value
    else:
        raise ValueError(f"Unknown type {kind}")
    if kind == "object" and field.fields is not None:
        result = dict(result)
        for child in field.fields:
            if child.name not in result:
                if child.required:
                    raise ValueError(f"{child.name}: required nested field is missing")
                continue
            value = result[child.name]
            if value is None:
                if not child.nullable:
                    raise ValueError(f"{child.name}: null is not allowed")
            else:
                try:
                    result[child.name] = convert(value, child)
                except (ValueError, TypeError, OverflowError) as error:
                    raise ValueError(f"{child.name}: {error}") from error
    if kind == "array" and field.items is not None:
        result = []
        for i, item in enumerate(value):
            if item is None:
                if not field.items.nullable:
                    raise ValueError(f"Item {i}: null is not allowed")
                result.append(None)
            else:
                try:
                    result.append(convert(item, field.items))
                except (ValueError, TypeError, OverflowError) as error:
                    raise ValueError(f"Item {i}: {error}") from error
    if field.minimum is not None and (isinstance(result, bool) or not isinstance(result, (int, float)) or result < field.minimum):
        raise ValueError(f"Value is below minimum {field.minimum} or is not numeric")
    if field.min_items is not None and len(result) < field.min_items:
        raise ValueError(f"Expected at least {field.min_items} array items")
    if field.maximum is not None and (isinstance(result, bool) or not isinstance(result, (int, float)) or result > field.maximum):
        raise ValueError(f"Value exceeds maximum {field.maximum} or is not numeric")
    if field.choices is not None and not any(result == choice and isinstance(result, bool) == isinstance(choice, bool) for choice in field.choices):
        raise ValueError("Value is not one of the allowed choices")
    # Check actual BSON encodability, including nested values and oversized integers.
    from bson import BSON
    try:
        BSON.encode({"value": result})
    except Exception as error:
        raise ValueError("Value cannot be represented safely in BSON") from error
    return result


def validator_for(schema: TargetSchema) -> dict:
    bson_types = {"string": "string", "integer": ["int", "long"], "number": ["double", "int", "long"],
                  "boolean": "bool", "date": "date", "object": "object", "array": "array"}
    def rule_for(field):
        kind = bson_types[field.type]
        kinds = list(kind) if isinstance(kind, list) else [kind]
        rule = {"bsonType": kinds + (["null"] if field.nullable else [])}
        if field.minimum is not None:
            rule["minimum"] = field.minimum
        if field.maximum is not None:
            rule["maximum"] = field.maximum
        if field.choices is not None:
            rule["enum"] = field.choices + ([None] if field.nullable else [])
        if field.fields is not None:
            rule["properties"] = {f.name: rule_for(f) for f in field.fields}
            required = [f.name for f in field.fields if f.required]
            if required:
                rule["required"] = required
        if field.items is not None:
            rule["items"] = rule_for(field.items)
        if field.min_items is not None:
            rule["minItems"] = field.min_items
        return rule
    properties = {field.name: rule_for(field) for field in schema.fields}
    body = {"bsonType": "object", "properties": properties}
    required = [field.name for field in schema.fields if field.required]
    if schema.record_key_fields:
        properties["docify_key"] = {"bsonType": "string"}
        required.append("docify_key")
    if required:
        body["required"] = required
    return {"$jsonSchema": body}


def validate_plan(datasets: list[Dataset], plan: ReviewPlan):
    if not plan.reviewed:
        raise ValueError("Review and approve the target schema and mappings before previewing")
    valid_pairs = {(dataset.id, source) for dataset in datasets for source in dataset.fields}
    names = {field.name for field in plan.schema_.fields}
    pairs = [(mapping.dataset_id, mapping.source) for mapping in plan.mappings]
    if len(pairs) != len(set(pairs)) or set(pairs) != valid_pairs:
        raise ValueError("Provide exactly one mapping or explicit skip for every source field")
    targets = set()
    for mapping in plan.mappings:
        if mapping.target is None:
            continue
        if mapping.target not in names:
            raise ValueError(f"Unknown target: {mapping.target}")
        if not mapping.confirmed:
            raise ValueError(f"Confirm mapping for {mapping.source}")
        pair = (mapping.dataset_id, mapping.target)
        if pair in targets:
            raise ValueError(f"Multiple source fields map to {mapping.target} in one dataset")
        targets.add(pair)


def build_preview(datasets: list[Dataset], plan: ReviewPlan, *, deduplicate_keys=True) -> dict:
    validate_plan(datasets, plan)
    schema = plan.schema_
    by_dataset = {}
    for mapping in plan.mappings:
        by_dataset.setdefault(mapping.dataset_id, {})[mapping.source] = mapping.target
    accepted, rejected, duplicates = [], [], []
    seen = {}
    fields = {field.name: field for field in schema.fields}
    for dataset in datasets:
        mappings = by_dataset[dataset.id]
        for record in dataset.records:
            document, decisions, errors = {}, [], []
            for source, target in mappings.items():
                if source not in record.values:
                    continue
                value = record.values[source]
                if target is None:
                    if schema.reject_unmapped and not missing(value):
                        errors.append({"field": source, "code": "unmapped", "message": "Nonempty source field is unmapped"})
                    continue
                field = fields[target]
                if missing(value):
                    if field.required:
                        if field.nullable:
                            document[target] = None
                        else:
                            errors.append({"field": target, "code": "required", "message": "Required non-null value is missing"})
                    # Omit absent optional values so an upsert does not clear previous data.
                    continue
                try:
                    converted = convert(value, field)
                    document[target] = converted
                    decisions.append({"source_field": source, "target_field": target, "target_type": field.type,
                                      "original": value, "converted": converted,
                                      "date_format": field.date_format if field.type == "date" else None})
                except (ValueError, TypeError, OverflowError) as error:
                    errors.append({"field": target, "code": "conversion", "message": str(error)})
            if schema.record_key_fields and not errors:
                try:
                    from .record_keys import composite_key
                    document["docify_key"] = composite_key(document, schema.record_key_fields)
                    decisions.append({"source_field": list(schema.record_key_fields), "target_field": "docify_key",
                                      "target_type": "string", "original": None, "converted": document["docify_key"],
                                      "generated": "typed-composite-v1"})
                except ValueError as error:
                    errors.append({"field": "docify_key", "code": "key_component", "message": str(error)})
            for field in schema.fields:
                if field.required and field.name not in document and not any(e["field"] == field.name for e in errors):
                    errors.append({"field": field.name, "code": "required", "message": "Required field has no source value"})
            envelope = {"source": record.source, "original": record.raw}
            if not document and not errors:
                errors.append({"field": "*", "code": "empty", "message": "No mapped nonempty values"})
            if errors:
                rejected.append({**envelope, "errors": errors})
                continue
            if schema.record_key and deduplicate_keys:
                value = document[schema.record_key]
                key = (type(value).__name__, value)
                if key in seen:
                    first = seen[key]
                    if first["document"] == document:
                        duplicates.append({**envelope, "key": value, "first_source": first["source"]})
                    else:
                        rejected.append({**envelope, "errors": [{"field": schema.record_key, "code": "duplicate_conflict",
                                         "message": "Different documents share this key; the first valid record wins", "first_source": first["source"]}]})
                    continue
            entry = {**envelope, "document": document, "transformations": decisions}
            # Leave room below the server's 16 MiB document limit for provenance.
            from bson import BSON
            try:
                size = len(BSON.encode(mongo_document(entry)))
            except (ValueError, TypeError, OverflowError):
                rejected.append({**envelope, "errors": [{"field": "*", "code": "provenance", "message": "Original values or decisions cannot be serialized safely"}]})
                continue
            if size > 15 * 1024 * 1024:
                rejected.append({**envelope, "errors": [{"field": "*", "code": "document_size", "message": "Document plus provenance exceeds 15 MiB"}]})
                continue
            accepted.append(entry)
            if schema.record_key and deduplicate_keys:
                seen[key] = entry
    total = sum(len(dataset.records) for dataset in datasets)
    return {"summary": {"total": total, "accepted": len(accepted), "rejected": len(rejected), "duplicates": len(duplicates)},
            "accepted": accepted, "rejected": rejected, "duplicates": duplicates,
            "schema": schema.model_dump(), "validator": validator_for(schema)}


def mongo_document(entry: dict) -> dict:
    original_json = dumps(entry["original"], sort_keys=True)
    metadata = {"source": entry["source"], "original_json": original_json,
                "source_hash": hashlib.sha256(original_json.encode()).hexdigest(), "transformations": entry["transformations"]}
    if "lineage" in entry:
        metadata["lineage"] = entry["lineage"]
    return {**entry["document"], "__docify": metadata}
