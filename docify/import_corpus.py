"""Pinned synthetic import tasks with independent reference rows and complete truth.

This is an application-task benchmark, not a reproduction of Valentine's data.
Variants of one domain family always stay together; generated holdout families
are synthetic transfer checks, not independent real-world generalization.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
from pathlib import Path
import random
from typing import Literal

from pydantic import Field, field_validator, model_validator

from .benchmark_support import read_json, write_json
from .evaluation import Artifact, Labels, StrictModel, artifact_bytes, strict_json
from .models import TargetSchema
from .parsers import MAX_BYTES, MAX_RECORDS

ARTIFACTS = ("source", "reference", "schema_file", "labels", "initial", "final")
VARIANTS = ("clean", "renamed", "abbreviated", "role-confusion", "dirty-values")
FAMILIES = {
    "development": {
        "students": ("student_id", "full_name", "email", "credits", "active", "start_date"),
        "orders": ("order_id", "customer", "email", "quantity", "paid", "order_date"),
        "devices": ("asset_id", "model", "owner_email", "quantity", "enabled", "installed_on"),
    },
    "holdout": {
        "shipments": ("tracking_id", "recipient", "contact_email", "weight", "delivered", "ship_date"),
        "invoices": ("invoice_id", "client", "billing_email", "amount", "settled", "issue_date"),
        "bookings": ("booking_id", "attendee", "email", "seats", "confirmed", "event_date"),
    },
}


class ImportCase(StrictModel):
    id: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    source_group: str = Field(min_length=1, max_length=100)
    domain: str = Field(min_length=1, max_length=100)
    split: Literal["development", "holdout"]
    variant: str = Field(min_length=1, max_length=100)
    records: int = Field(ge=1, le=MAX_RECORDS)
    source: Artifact
    reference: Artifact
    schema_file: Artifact
    labels: Artifact
    initial: Artifact
    final: Artifact
    representation: Literal["flat", "nested-json"] = "flat"
    scenario: Literal["import-task", "view-unionable"] = "import-task"


class ImportManifest(StrictModel):
    format: Literal["docify.import-corpus"]
    format_version: Literal[1]
    seed: int = Field(ge=0, le=2**31-1)
    data_kind: Literal["synthetic", "real", "mixed"]
    provenance: str = Field(min_length=1, max_length=4000)
    cases: list[ImportCase] = Field(min_length=1, max_length=200)

    @field_validator("format_version", mode="before")
    @classmethod
    def version_integer(cls, value):
        if type(value) is not int:
            raise ValueError("Import corpus version must be an integer")
        return value

    @model_validator(mode="after")
    def identities(self):
        if len({c.id for c in self.cases}) != len(self.cases):
            raise ValueError("Import case IDs must be unique")
        groups, sources, references = {}, {}, {}
        for case in self.cases:
            for registry, key in ((groups, case.source_group), (sources, case.source.sha256),
                                  (references, case.reference.sha256)):
                if key in registry and registry[key] != case.split:
                    raise ValueError("Source families and identical tables cannot cross import splits")
                registry[key] = case.split
        return self


def load_import_manifest(path):
    path = Path(path)
    manifest = ImportManifest.model_validate(read_json(path))
    # Hash verification includes holdout bytes, but does not parse annotations.
    for case in manifest.cases:
        if case.source.sha256 == case.reference.sha256:
            raise ValueError("Import source and reference bytes must be independently supplied")
        for name in ARTIFACTS:
            artifact_bytes(path.parent, getattr(case, name), 20 * 1024 * 1024 if name in {"labels", "final", "initial"} else MAX_BYTES)
    return manifest, hashlib.sha256(path.read_bytes()).hexdigest()


def csv_bytes(headers, rows):
    text = io.StringIO(newline="")
    writer = csv.writer(text); writer.writerow(headers); writer.writerows(rows)
    return text.getvalue().encode("utf-8")


def _business(fields, i, seed):
    day = i % 27 + 1
    return dict(zip(fields, (f"{seed:06d}-{i:07d}", f"Person {seed} {i}", f"user{i}@domain{seed}.example",
        i % 18 + 1, i % 2 == 0, {"$date": f"2026-02-{day:02d}T00:00:00.000Z"}), strict=True))


def _raw(document, fields):
    return [str(document[fields[0]]), document[fields[1]], document[fields[2]], str(document[fields[3]]),
        "yes" if document[fields[4]] else "no", document[fields[5]]["$date"][:10]]


def prepare_import_corpus(output, *, sizes=(100, 1000), seed=42):
    output = Path(output)
    if output.exists():
        raise ValueError("Import corpus output already exists; use a new directory")
    if type(seed) is not int or not 0 <= seed < 2**31:
        raise ValueError("Invalid import corpus seed")
    if not sizes or len(sizes) > 5 or len(set(sizes)) != len(sizes) or any(type(n) is not int or not 10 <= n <= 10_000 for n in sizes):
        raise ValueError("Choose one to five distinct input sizes in 10..10000")
    if len(sizes) * len(VARIANTS) * 6 > 200:
        raise ValueError("Too many generated import cases")
    output.mkdir(parents=True, mode=0o700)
    cases = []

    def save(name, raw):
        if not isinstance(raw, bytes):
            raw = (json.dumps(raw, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode()
        (output / name).write_bytes(raw)
        return {"path": name, "sha256": hashlib.sha256(raw).hexdigest()}

    try:
        for split, families in FAMILIES.items():
            for domain, fields in families.items():
                family_seed = (seed + int(hashlib.sha256(domain.encode()).hexdigest()[:6], 16)) % 900_000
                schema = {"fields": [{"name": name, "type": kind, "required": True, "nullable": False,
                    **({"minimum": 0, "maximum": 1000} if kind == "integer" else {})}
                    for name, kind in zip(fields, ("string", "string", "string", "integer", "boolean", "date"), strict=True)],
                    "record_key": fields[0]}
                reference = [_raw(_business(fields, i, family_seed + 900_001), fields) for i in range(1, 65)]
                target_order = list(range(len(fields))); random.Random(family_seed).shuffle(target_order)
                target_fields = [fields[i] for i in target_order]
                ref = save(f"{domain}-reference.csv", csv_bytes(target_fields, [[r[i] for i in target_order] for r in reference]))
                schema_artifact = save(f"{domain}-schema.json", schema)
                for size in sizes:
                    for variant in VARIANTS:
                        name = f"{domain}-{variant}-{size}"
                        headers = list(fields)
                        if variant in {"renamed", "dirty-values"}:
                            headers = ["Record number", "Display name", "Electronic mail", "Units", "Status", "Effective date"]
                        elif variant == "abbreviated":
                            headers = [domain + "_" + "".join(c for c in h if c not in "aeiou") for h in fields]
                        elif variant == "role-confusion":
                            headers = [fields[0], fields[1], fields[2], fields[4] + "_count", fields[3] + "_flag", fields[5]]
                        headers += ["internal_note"]
                        order = list(range(len(headers))); random.Random(family_seed + size + len(variant)).shuffle(order)
                        shuffled_headers = [headers[j] for j in order]
                        rows, labels, expected, initial = [], [], {}, []
                        for i in range(1, size + 1):
                            doc = _business(fields, i, family_seed)
                            raw = _raw(doc, fields) + ["batch annotation"]
                            outcome, errors = "accepted", None
                            if variant == "dirty-values":
                                if i % 19 == 0:
                                    raw[3] = "not-a-number"; outcome = "rejected"; errors = [{"field": fields[3], "code": "conversion"}]
                                elif i % 17 == 0:
                                    raw[5] = "2026-02-31"; outcome = "rejected"; errors = [{"field": fields[5], "code": "conversion"}]
                                elif i % 13 == 0:
                                    raw[0] = ""; outcome = "rejected"; errors = [{"field": fields[0], "code": "required"}]
                                elif i % 11 == 0 and labels[-1]["outcome"] == "accepted":
                                    raw = [rows[-1][order.index(j)] for j in range(len(headers))]
                                    outcome = "duplicate"
                            rows.append([raw[j] for j in order])
                            label = {"row": i, "outcome": outcome}
                            if outcome == "accepted":
                                label["document"] = doc
                                expected[doc[fields[0]]] = doc
                                if i % 3 == 0:
                                    before = {**doc, "retained_note": "preserve-existing-unmapped-field"}
                                    if i % 2 == 0: before[fields[3]] += 100
                                    initial.append(before)
                            elif errors:
                                label["errors"] = errors
                            labels.append(label)
                        untouched = {**_business(fields, size + 100_001, family_seed), "retained_note": "untouched-record"}
                        initial.append(untouched)
                        final = {d[fields[0]]: dict(d) for d in initial}
                        for key, doc in expected.items(): final[key] = {**final.get(key, {}), **doc}
                        annotations = {"fields": [{"source": headers[j], "target": fields[j] if j < 6 else None} for j in order], "rows": labels}
                        cases.append({"id": name, "source_group": domain, "domain": domain, "split": split, "variant": variant,
                            "records": size, "source": save(name + ".csv", csv_bytes(shuffled_headers, rows)),
                            "reference": ref, "schema_file": schema_artifact, "labels": save(name + "-labels.json", annotations),
                            "initial": save(name + "-initial.json", initial), "final": save(name + "-final.json", list(final.values()))})
        payload = {"format": "docify.import-corpus", "format_version": 1, "seed": seed, "data_kind": "synthetic",
            "provenance": "Generated business records; disjoint source/reference identities; shuffled columns; full field, row and final-state truth. "
                "All variants and sizes of a domain family stay in one split. Holdout is synthetic transfer across domain families, not independent real-world evidence.",
            "cases": cases}
        ImportManifest.model_validate(payload)
        write_json(output / "manifest.json", payload)
        return payload
    except BaseException:
        write_json(output / "incomplete.json", {"status": "failed"})
        raise


def load_truth(root, case, dataset, schema):
    """Called only after inference and the unassisted preview have completed."""
    labels = Labels.model_validate(strict_json(artifact_bytes(root, case.labels, 20 * 1024 * 1024)))
    if len(labels.fields) != len(dataset.fields) or {f.source for f in labels.fields} != set(dataset.fields):
        raise ValueError("Label every source field exactly once")
    targets = [f.target for f in labels.fields if f.target is not None]
    if len(targets) != len(set(targets)) or not set(targets) <= {f.name for f in schema.fields}:
        raise ValueError("Import truth requires valid one-to-one target mappings or explicit skips")
    if len(labels.rows) != len(dataset.records) or {r.row for r in labels.rows} != set(range(1, len(dataset.records)+1)):
        raise ValueError("Label every parsed input row exactly once")
    return labels


def native_documents(documents):
    """Decode the restricted date representation used by this corpus."""
    from bson import json_util
    return json_util.loads(json.dumps(documents))
