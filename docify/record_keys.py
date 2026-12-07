"""Stable, typed record identity. No delimiter-dependent concatenation."""
import hashlib
import json
from datetime import datetime, timezone


def composite_key(document, fields):
    components = []
    for field in fields:
        value = document.get(field)
        if isinstance(value, datetime):
            if value.tzinfo is None:
                value = value.replace(tzinfo=timezone.utc)
            kind, value = "date", value.astimezone(timezone.utc).isoformat(timespec="milliseconds")
        elif isinstance(value, int) and not isinstance(value, bool):
            kind, value = "integer", str(value)
        elif isinstance(value, str) and value:
            kind = "string"
        else:
            raise ValueError(f"Key component {field} must have a nonempty string, integer or date value")
        components.append([field, kind, value])
    raw = json.dumps(components, ensure_ascii=False, separators=(",", ":")).encode()
    return "dk1_" + hashlib.sha256(raw).hexdigest()
