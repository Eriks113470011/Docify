"""Synthetic Valentine-inspired scenarios, with a shared flat/nested view.

These are NEW fixtures, not the published Valentine datasets. Entity identities
and correspondences are generator truth. Semantic key resolution is not supplied
to matchers and is not implemented by this schema-matching benchmark.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import random
from typing import Literal

from pydantic import Field, model_validator

from .benchmark_support import read_json, write_json
from .evaluation import Artifact, StrictModel, artifact_bytes
from .import_corpus import FAMILIES, csv_bytes
from .parsers import MAX_BYTES, parse_file

SCENARIOS = ("unionable", "view-unionable", "joinable", "semantically-joinable")
REPRESENTATIONS = ("flat", "nested-json")
NOISE = ("clean", "noisy")


class RelatednessCase(StrictModel):
    id: str = Field(pattern=r"^[a-z0-9_-]{1,100}$")
    source_group: str
    split: Literal["development", "holdout"]
    scenario: Literal["unionable", "view-unionable", "joinable", "semantically-joinable"]
    representation: Literal["flat", "nested-json"]
    noise: Literal["clean", "noisy"]
    rows: int = Field(ge=10, le=1000, strict=True)
    source: Artifact
    target: Artifact
    labels: Artifact


class RelatednessManifest(StrictModel):
    format: Literal["docify.relatedness-corpus"]
    format_version: Literal[1]
    seed: int = Field(ge=0, le=2**31-1, strict=True)
    data_kind: Literal["synthetic"]
    provenance: str
    cases: list[RelatednessCase] = Field(min_length=1, max_length=200)

    @model_validator(mode="after")
    def separated(self):
        if len({c.id for c in self.cases}) != len(self.cases):
            raise ValueError("Relatedness case IDs must be unique")
        groups, tables = {}, {}
        for c in self.cases:
            for registry, keys in ((groups, [c.source_group]), (tables, [c.source.sha256, c.target.sha256])):
                for key in keys:
                    if key in registry and registry[key] != c.split:
                        raise ValueError("Domain families and identical tables cannot cross relatedness splits")
                    registry[key] = c.split
        return self


def load_relatedness(path):
    path = Path(path)
    manifest = RelatednessManifest.model_validate(read_json(path))
    for c in manifest.cases:
        for a in (c.source, c.target, c.labels):
            artifact_bytes(path.parent, a, MAX_BYTES)
    return manifest, hashlib.sha256(path.read_bytes()).hexdigest()


def common_table(path, raw, sample_rows):
    """Preserve named paths; keep arrays as atomic canonical JSON cells.

    No array explosion, inferred entity links, target aliases or oracle-dependent
    renaming. Both matchers receive exactly these headers and clipped cells.
    """
    ds = parse_file(path, raw, "relatedness")
    headers = ds.fields
    def cell(value):
        text = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) if isinstance(value, (dict, list)) else "" if value is None else str(value)
        return text[:160]
    rows = [[cell(record.values.get(h)) for h in headers] for record in ds.records[:sample_rows]]
    return headers, rows, len(ds.records)


def prepare_relatedness(output, *, rows=100, seed=42):
    output = Path(output)
    if output.exists(): raise ValueError("Relatedness output already exists")
    if type(rows) is not int or not 10 <= rows <= 1000 or type(seed) is not int or not 0 <= seed < 2**31:
        raise ValueError("Relatedness rows must be 10..1000 and seed must be a nonnegative 31-bit integer")
    output.mkdir(parents=True, mode=0o700)
    cases = []
    def save(name, value):
        raw = value if isinstance(value, bytes) else (json.dumps(value, ensure_ascii=False, allow_nan=False)+"\n").encode()
        (output/name).write_bytes(raw)
        return {"path": name, "sha256": hashlib.sha256(raw).hexdigest()}
    def nested(flat):
        result = {}
        for path, value in flat.items():
            cursor = result; parts = path.split(".")
            for part in parts[:-1]: cursor = cursor.setdefault(part, {})
            cursor[parts[-1]] = value
        return result
    try:
        for split, families in FAMILIES.items():
            for domain, names in families.items():
                salt = seed + int(hashlib.sha256(domain.encode()).hexdigest()[:6], 16)
                paths = {"key": "identity."+names[0], "name": "profile."+names[1], "email": "contact."+names[2],
                    "count": "metrics."+names[3], "active": "status."+names[4], "date": "timeline."+names[5],
                    "billing": "billing.code", "shipping": "shipping.code", "items": "items",
                    "left_only": "source.private_note", "right_only": "destination.audit_note"}
                def value(role, i, semantic=False):
                    values = {"key": f"{domain}_{i:07d}", "name": f"Contact {salt} {i}", "email": f"user{i}@d{salt}.example",
                        "count": i % 23+1, "active": i % 2 == 0, "date": f"2026-03-{i%27+1:02d}",
                        "billing": "B"+str(i % 11), "shipping": "S"+str(i % 13),
                        "items": [{"sku": f"SKU{i%7}", "detail": {"quantity": i%3+1}}] if i % 4 else [],
                        "left_only": "internal source annotation", "right_only": "destination audit annotation"}
                    return f"{i:07d}::{domain.upper()}" if role == "key" and semantic else values[role]
                for scenario in SCENARIOS:
                    roles = ["key", "name", "email", "count", "active", "date", "billing", "shipping", "items"]
                    if scenario == "unionable": left_roles, right_roles = roles, roles
                    elif scenario == "view-unionable": left_roles, right_roles = roles[:6]+["left_only"], roles[:6]+["right_only"]
                    else: left_roles, right_roles = ["key", "name", "email", "billing"], ["key", "count", "active", "date", "shipping"]
                    left_ids = list(range(1, rows+1))
                    right_ids = list(range(rows+1, 2*rows+1)) if scenario in {"unionable", "view-unionable"} else list(range(rows//2+1, rows//2+rows+1))
                    if scenario in {"joinable", "semantically-joinable"}:
                        # Keep overlap visible in the fixed prefix sample, rather
                        # than accidentally sampling only disjoint partitions.
                        # The fabrication policy is fixed before any scoring.
                        from itertools import zip_longest
                        common = sorted(set(left_ids)&set(right_ids))
                        weave = lambda unique: [v for pair in zip_longest(common, unique) for v in pair if v is not None]
                        left_ids = weave(sorted(set(left_ids)-set(common)))
                        right_ids = weave(sorted(set(right_ids)-set(common)))
                    for representation in REPRESENTATIONS:
                        for noise in NOISE:
                            case_id = f"{domain}-{scenario}-{representation}-{noise}"
                            def header(role, target=False):
                                p = paths[role]
                                if target and noise == "noisy":
                                    p = ".".join("".join(c for c in segment if c not in "aeiou") or "x" for segment in p.split("."))
                                return p if representation == "nested-json" else p.replace(".", "_")
                            lhs, rhs = list(left_roles), list(right_roles)
                            random.Random(salt+len(scenario)).shuffle(lhs)
                            random.Random(salt+len(scenario)+1).shuffle(rhs)
                            left = [{header(k): value(k, i) for k in lhs} for i in left_ids]
                            right = [{header(k, True): value(k, i, scenario == "semantically-joinable") for k in rhs} for i in right_ids]
                            extension = ".json" if representation == "nested-json" else ".csv"
                            def serialize(documents):
                                if representation == "nested-json": return [nested(d) for d in documents]
                                return csv_bytes(list(documents[0]), [[json.dumps(v, sort_keys=True, separators=(",", ":")) if isinstance(v, (list, dict)) else str(v) for v in d.values()] for d in documents])
                            positives = [[header(k), header(k, True)] for k in lhs if k in rhs]
                            truth = {"source_headers": list(left[0]), "target_headers": list(right[0]), "positive_pairs": positives,
                                "logical_row_overlap": len(set(left_ids)&set(right_ids)),
                                "exact_key_overlap": 0 if scenario == "semantically-joinable" else len(set(left_ids)&set(right_ids)),
                                "scope": "Column correspondences only. Logical entity identities are generator truth; semantic row resolution and joins are not executed."}
                            cases.append({"id": case_id, "source_group": domain, "split": split, "scenario": scenario,
                                "representation": representation, "noise": noise, "rows": rows,
                                "source": save(case_id+"-source"+extension, serialize(left)),
                                "target": save(case_id+"-target"+extension, serialize(right)),
                                "labels": save(case_id+"-labels.json", truth)})
        payload = {"format": "docify.relatedness-corpus", "format_version": 1, "seed": seed, "data_kind": "synthetic",
            "provenance": "New synthetic scenarios inspired by Valentine Section III. Unionable: complete shared schema, disjoint rows. View-unionable: partial shared schema, disjoint rows. Joinable: complementary attributes with 50% logical and exact key overlap. Semantically-joinable: the same logical overlap with zero exact key overlap due to representation changes. Not the published Valentine corpus. Arrays are atomic and object leaf paths remain named. Domain families are disjoint across development and holdout.", "cases": cases}
        RelatednessManifest.model_validate(payload)
        write_json(output/"manifest.json", payload)
        return payload
    except BaseException:
        write_json(output/"incomplete.json", {"status": "failed"})
        raise
