"""Read-only filtering over a stored preview, never an import selection."""
from collections import Counter
from datetime import date, datetime

KINDS = {"accepted", "rejected", "duplicates", "unmatched"}
SEARCH_FIELDS = ("document", "original", "source", "errors", "key", "reason", "target", "first_source")


def _source(entry):
    source = entry.get("source") or {}
    return str(source.get("dataset_id") or "unknown"), str(source.get("file_name") or "Unknown source")


def _errors(entry):
    return [(str(error.get("field") or "*"), str(error.get("code") or "unknown")) for error in entry.get("errors", [])]


def _contains(entry, query):
    if not query: return True
    stack = [entry[key] for key in SEARCH_FIELDS if key in entry]
    while stack:
        value = stack.pop()
        if isinstance(value, dict):
            stack.extend(value.values())
        elif isinstance(value, (list, tuple)):
            stack.extend(value)
        else:
            text = (value.isoformat() if isinstance(value, (date, datetime)) else
                    "null" if value is None else "true" if value is True else "false" if value is False else str(value))
            if query in text.casefold(): return True
    return False


def browse_preview(preview, *, kind="accepted", query="", source_id="", error_field="", error_code="", offset=0, limit=25, download=False):
    if kind not in KINDS: raise ValueError("Choose accepted, rejected, duplicate or unmatched records")
    if not 1 <= limit <= 100 or not 0 <= offset <= 100_000: raise ValueError("Invalid preview pagination")
    if len(query) > 100 or len(source_id) > 64 or len(error_field) > 256 or len(error_code) > 64:
        raise ValueError("Preview search/filter values exceed the supported limits")
    if kind != "rejected" and (error_field or error_code):
        raise ValueError("Error field/code filters apply to rejected records only")
    records = preview.get(kind, [])
    needle = query.strip().casefold()
    sources, fields, codes, names, matched = Counter(), Counter(), Counter(), {}, []
    for entry in records:
        identity, filename = _source(entry)
        sources[identity] += 1; names[identity] = filename
        issues = _errors(entry)
        fields.update({field for field, _ in issues}); codes.update({code for _, code in issues})
        if source_id and identity != source_id: continue
        # Both predicates must describe the SAME error, not two different errors.
        if (error_field or error_code) and not any((not error_field or field == error_field) and
                                                   (not error_code or code == error_code) for field, code in issues): continue
        if _contains(entry, needle): matched.append(entry)
    total = len(matched)
    # A filter or a preview change cannot strand the browser past the last page.
    effective = min(offset, ((total - 1) // limit) * limit) if total else 0
    selected = matched if download else matched[effective:effective + limit]
    return {"kind": kind, "filters": {"query": query.strip(), "source_id": source_id, "error_field": error_field, "error_code": error_code},
            "category_total": len(records), "matched_count": total, "records": selected,
            "offset": 0 if download else effective, "requested_offset": offset, "limit": None if download else limit,
            "next_offset": None if download or effective + len(selected) >= total else effective + limit,
            "previous_offset": None if download or not effective else max(0, effective - limit),
            "facets": {"sources": [{"id": identity, "file_name": names[identity], "count": sources[identity]}
                                    for identity in sorted(sources, key=lambda key: (names[key].casefold(), key))],
                       "error_fields": [{"value": value, "count": fields[value]} for value in sorted(fields)],
                       "error_codes": [{"value": value, "count": codes[value]} for value in sorted(codes)]},
            "import_accepted_count": len(preview["accepted"]),
            "note": "View filters only. Import uses the entire validated accepted batch. Facet counts cover this whole category and count each entry once per field/code. Primary source filters use the entry's own source. Search is a case-insensitive literal substring over business/original values, source labels, keys and issue text."}
