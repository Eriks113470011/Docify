"""Conservative inference and explainable field matching. No LLM is required."""
from __future__ import annotations

import json
import math
import re
from collections import Counter
from datetime import date, datetime
from difflib import SequenceMatcher

from .models import Dataset, FieldSpec, TargetSchema

ALIASES = {
    "student_id": ["student id", "student number", "student_number", "studentId", "sid", "student no"],
    "first_name": ["firstName", "first name", "given name", "given_name"],
    "last_name": ["lastName", "last name", "surname", "family name"],
    "email": ["email address", "email_address", "emailAddress", "e-mail"],
    "birth_date": ["dob", "date of birth", "birth date", "birthDate"],
    "active": ["is active", "is_active", "enabled", "isActive"],
    "postal_code": ["zip", "zip code", "zipcode", "postal code", "postalCode"],
    "gpa": ["grade point average", "grade_point_average"],
}
TRUE = {"true", "yes", "y", "1"}
FALSE = {"false", "no", "n", "0"}


def normalize(name: str) -> str:
    name = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name)
    name = re.sub(r"[^a-zA-Z0-9]+", "_", name).strip("_").lower()
    if not name or not name[0].isalpha():
        name = "field_" + name
    return name[:64]


def canonical(name: str) -> str:
    normalized = normalize(name)
    for target, aliases in ALIASES.items():
        if normalized in {target, *(normalize(alias) for alias in aliases)}:
            return target
    return normalized


def missing(value) -> bool:
    return value is None or isinstance(value, str) and not value.strip()


def identifier(name: str) -> bool:
    normalized = canonical(name)
    return normalized == "id" or normalized.endswith(("_id", "_code")) or any(
        word in normalized for word in ("phone", "postal", "zip", "ssn"))


def value_type(value, field_name="") -> str:
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (date, datetime)):
        return "date"
    if isinstance(value, dict):
        return "object"
    if isinstance(value, list):
        return "array"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number" if math.isfinite(value) else "string"
    value = str(value).strip()
    if identifier(field_name) or re.fullmatch(r"[+-]?0\d+", value):
        return "string"
    if value.lower() in (TRUE | FALSE) - {"0", "1"}:
        return "boolean"
    if re.fullmatch(r"[+-]?\d+", value):
        return "integer"
    if re.fullmatch(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?", value):
        return "number"
    if re.match(r"^\d{4}-\d{2}-\d{2}(?:$|T| )", value):
        try:
            datetime.fromisoformat(value.replace("Z", "+00:00"))
            return "date"
        except ValueError:
            pass
    return "string"


def profile_dataset(dataset: Dataset) -> dict:
    profiles = []
    for name in dataset.fields:
        values = [record.values.get(name) for record in dataset.records]
        present = [value for value in values if not missing(value)]
        types = Counter(value_type(value, name) for value in present)
        typeset = set(types)
        inferred = next(iter(typeset)) if len(typeset) == 1 else "number" if typeset and typeset <= {"integer", "number"} else "string"
        if identifier(name):
            inferred = "string"
        if canonical(name) == "active" and present and all(str(v).lower().strip() in TRUE | FALSE for v in present):
            inferred = "boolean"
        warnings = []
        if any(isinstance(v, str) and re.fullmatch(r"[+-]?0\d+", v.strip()) for v in present):
            warnings.append("Leading zeros detected; keep as string unless explicitly changed.")
        if any(isinstance(v, str) and re.match(r"^\d{1,2}[/-]\d{1,2}[/-]\d{2,4}$", v.strip()) for v in present):
            warnings.append("Date order is uncertain; choose a date field and mdy or dmy explicitly.")
        if len(typeset) > 1 and not typeset <= {"integer", "number"}:
            warnings.append("Mixed value types; review before conversion.")
        if not present:
            warnings.append("No nonempty values; type inference is unavailable.")
        samples = list(dict.fromkeys(json.dumps(value, default=str, sort_keys=True) for value in present))[:4]
        profiles.append({"source": name, "suggested_name": canonical(name), "inferred_type": inferred,
                         "observed_types": dict(types), "missing_count": len(values) - len(present),
                         "record_count": len(values), "unique_count": len(set(json.dumps(v, default=str, sort_keys=True) for v in present)),
                         "samples": [json.loads(sample) for sample in samples], "warnings": warnings})
    return {"id": dataset.id, "file_name": dataset.file_name, "format": dataset.format,
            "record_count": len(dataset.records), "fields": profiles}


def infer_schema(profiles: list[dict]) -> TargetSchema:
    grouped = {}
    for dataset in profiles:
        for profile in dataset["fields"]:
            grouped.setdefault(profile["suggested_name"], []).append(profile)
    fields = []
    for name, group in grouped.items():
        types = {p["inferred_type"] for p in group}
        kind = next(iter(types)) if len(types) == 1 else "number" if types <= {"integer", "number"} else "string"
        fields.append(FieldSpec(name=name, type=kind, aliases=ALIASES.get(name, [])))
    key = next((f for f in fields if f.name == "student_id"), None)
    if key:
        key.required, key.nullable = True, False
    return TargetSchema(fields=fields, record_key=key.name if key else None)


def compatibility(profile: dict, field: FieldSpec) -> float:
    inferred = profile["inferred_type"]
    if inferred == field.type:
        return 1.0
    if field.type == "string" and inferred not in {"object", "array"}:
        return 0.85
    if field.type == "number" and inferred == "integer":
        return 1.0
    samples = profile["samples"]
    if field.type == "boolean" and samples and all(str(v).lower() in TRUE | FALSE for v in samples):
        return 0.9
    return 0.2


def value_pattern_score(profile: dict, field: FieldSpec) -> float:
    """Independent evidence from observed values, rather than header spelling."""
    samples = profile["samples"]
    if not samples:
        return 0.0
    if field.name == "email":
        return sum(bool(re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", str(v))) for v in samples) / len(samples)
    if field.name == "postal_code":
        return sum(bool(re.fullmatch(r"\d{5}(?:-\d{4})?", str(v))) for v in samples) / len(samples)
    if field.type == "boolean":
        return sum(str(v).strip().lower() in TRUE | FALSE for v in samples) / len(samples)
    if identifier(field.name):
        return sum(isinstance(v, (str, int)) and not isinstance(v, bool) for v in samples) / len(samples)
    return compatibility(profile, field)


METHODS = ("exact", "name", "aliases", "hybrid")


def rank_candidates(profile: dict, schema: TargetSchema, method: str = "hybrid") -> list[dict]:
    """Expose comparable evidence for evaluation; default scoring is unchanged."""
    if method not in METHODS:
        raise ValueError(f"Unknown mapping method: {method}")
    candidates = []
    source = normalize(profile["source"])
    for field in schema.fields:
        targets = {normalize(field.name)}
        if method in {"aliases", "hybrid"}:
            targets.update(normalize(alias) for alias in field.aliases)
        if method in {"aliases", "hybrid"} and canonical(profile["source"]) == field.name:
            name_score, reason = 1.0, "Canonical name or known alias"
        elif source in targets:
            name_score, reason = 1.0, "Exact normalized name or target alias"
        else:
            name_score = 0.0 if method == "exact" else max(SequenceMatcher(None, source, target).ratio() for target in targets)
            reason = "Exact normalized name only" if method == "exact" else "Similar field name"
        tokens = max(len(set(source.split("_")) & set(t.split("_"))) / max(1, len(set(source.split("_")) | set(t.split("_")))) for t in targets)
        kind, pattern = compatibility(profile, field), value_pattern_score(profile, field)
        score = name_score
        if method == "hybrid":
            score = 0.6 * name_score + 0.15 * tokens + 0.15 * kind + 0.1 * pattern
            if name_score == 1:
                score = 0.8 + 0.1 * kind + 0.1 * pattern
        candidates.append({"target": field.name, "score": round(score, 4), "name_similarity": round(name_score, 4),
                           "token_overlap": round(tokens, 4), "type_compatibility": kind,
                           "value_pattern": round(pattern, 4), "reason": reason})
    return sorted(candidates, key=lambda item: item["score"], reverse=True)


def suggest_mappings(profiles: list[dict], schema: TargetSchema, *, method: str = "hybrid") -> list[dict]:
    result = []
    for dataset in profiles:
        pending = []
        for profile in dataset["fields"]:
            candidates = rank_candidates(profile, schema, method)
            best = candidates[0]
            margin = best["score"] - (candidates[1]["score"] if len(candidates) > 1 else 0)
            target = best["target"] if best["score"] >= 0.55 else None
            review = target is None or best["score"] < 0.86 or margin < 0.12 or best["type_compatibility"] < 0.7 or bool(profile["warnings"])
            pending.append({"dataset_id": dataset["id"], "source": profile["source"], "target": target,
                            "score": best["score"], "review_required": review, "confirmed": False,
                            "reason": best["reason"], "candidates": candidates[:3]})
        counts = Counter(item["target"] for item in pending if item["target"])
        for item in pending:
            if item["target"] and counts[item["target"]] > 1:
                item["review_required"] = True
                item["reason"] = "Several source fields suggest the same target; choose one."
        result.extend(pending)
    return result
