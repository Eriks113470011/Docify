"""Nested JSON import fixtures through the existing app parser and converter.

Scalar source paths are mapped to supplied destination fields. Arrays retain
embedded objects, nulls, empty lists and item order. No arbitrary array explosion
or inferred semantic entity join is claimed.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
from copy import deepcopy
from pathlib import Path

from .benchmark_support import read_json, write_json
from .import_corpus import ImportManifest, prepare_import_corpus


def prepare_nested_imports(output, *, sizes=(100, 1000), seed=42):
    output = Path(output)
    # New output only. The existing V1.9 results and corpus are never edited.
    original = prepare_import_corpus(output, sizes=sizes, seed=seed)
    cases = []
    def save(name, value):
        raw = (json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))+"\n").encode()
        if len(raw) > 10*1024*1024: raise ValueError("Nested fixture exceeds the import byte budget")
        (output/name).write_bytes(raw)
        return {"path": name, "sha256": hashlib.sha256(raw).hexdigest()}
    def items(i):
        if i % 11 == 0: return None
        if i % 7 == 0: return []
        return [{"item_id": f"line-{i}-1", "details": {"quantity": str(i%3+1), "label": "first"}},
                {"item_id": f"line-{i}-2", "details": {"quantity": "2", "label": "second"}}]
    def expected_items(value):
        value = deepcopy(value)
        for child in value or []: child["details"]["quantity"] = int(child["details"]["quantity"])
        return value
    for c in original["cases"]:
        labels = read_json(output/c["labels"]["path"], 20*1024*1024)
        schema = read_json(output/c["schema_file"]["path"])
        schema["fields"].append({"name": "items", "type": "array", "required": True, "nullable": True,
            "items": {"name": "item", "type": "object", "nullable": False, "fields": [
                {"name": "item_id", "type": "string", "required": True, "nullable": False},
                {"name": "details", "type": "object", "required": True, "nullable": False, "fields": [
                    {"name": "quantity", "type": "integer", "required": True, "nullable": False, "minimum": 0},
                    {"name": "label", "type": "string", "required": True, "nullable": False}]}]}})
        source = list(csv.DictReader(io.StringIO((output/c["source"]["path"]).read_text())))
        nested = []
        for i, (row, label) in enumerate(zip(source, labels["rows"], strict=True), 1):
            value = items(i)
            if label["outcome"] == "duplicate": value = deepcopy(nested[-1]["items"])
            doc = {"payload": row, "items": value}
            # Add independently declared missing/invalid nested values without
            # disturbing the original invalid-row and exact-duplicate cases.
            if c["variant"] == "dirty-values" and label["outcome"] == "accepted" and (i == len(source) or labels["rows"][i]["outcome"] != "duplicate"):
                if i % 23 == 0:
                    doc.pop("items"); label.clear(); label.update(row=i, outcome="rejected", errors=[{"field": "items", "code": "required"}])
                elif i % 29 == 0:
                    doc["items"] = [{"item_id": "invalid", "details": {"quantity": "not-an-integer", "label": "invalid"}}]
                    label.clear(); label.update(row=i, outcome="rejected", errors=[{"field": "items", "code": "conversion"}])
            if label["outcome"] == "accepted": label["document"]["items"] = expected_items(value)
            nested.append(doc)
        for field in labels["fields"]: field["source"] = "payload."+field["source"]
        labels["fields"].append({"source": "items", "target": "items"})
        reference = list(csv.DictReader(io.StringIO((output/c["reference"]["path"]).read_text())))
        for i, row in enumerate(reference, 1): row["items"] = items(i+900001)
        initial = read_json(output/c["initial"]["path"], 20*1024*1024)
        for i, doc in enumerate(initial, 1): doc["items"] = expected_items(items(i+700001))
        key = schema["record_key"]; final = {doc[key]: deepcopy(doc) for doc in initial}
        for label in labels["rows"]:
            if label["outcome"] == "accepted":
                doc = label["document"]; final[doc[key]] = {**final.get(doc[key], {}), **doc}
        name = c["id"]+"-nested"
        cases.append({**c, "id": name, "representation": "nested-json", "scenario": "view-unionable",
            "source": save(name+".json", nested), "reference": save(name+"-reference.json", reference),
            "schema_file": save(name+"-schema.json", schema), "labels": save(name+"-labels.json", labels),
            "initial": save(name+"-initial.json", initial), "final": save(name+"-final.json", list(final.values()))})
    payload = {**original, "cases": cases,
        "provenance": "Synthetic nested JSON extension of the V1.9 import fixtures. Dotted scalar source paths, arrays of objects containing nested details, empty arrays, null arrays, missing required arrays and invalid nested item values. Supplied target schemas and explicit reviewed mappings; not automatic schema discovery or semantic entity consolidation. Domain families remain disjoint across splits."}
    ImportManifest.model_validate(payload); write_json(output/"manifest.json", payload)
    return payload


def prepare_final_benchmark(output, *, sizes=(100, 1000), rows=100, seed=42):
    from .relatedness_corpus import prepare_relatedness
    output = Path(output)
    if output.exists(): raise ValueError("Final benchmark output already exists")
    output.mkdir(parents=True, mode=0o700)
    try:
        matching = prepare_relatedness(output/"relatedness", rows=rows, seed=seed)
        imports = prepare_nested_imports(output/"nested-imports", sizes=sizes, seed=seed)
        result = {"format": "docify.final-benchmark-inputs", "relatedness_manifest": "relatedness/manifest.json",
            "nested_import_manifest": "nested-imports/manifest.json", "matching_cases": len(matching["cases"]),
            "nested_import_cases": len(imports["cases"]), "evaluated": False}
        write_json(output/"suite.json", result); return result
    except BaseException:
        write_json(output/"incomplete.json", {"status": "failed"}); raise
