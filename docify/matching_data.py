"""Shared offline corpus validation and per-field experiment metrics."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from .engine import validate_plan
from .evaluation import Labels, artifact_bytes, mapping_metrics, ratio, strict_json
from .inference import profile_dataset, rank_candidates
from .matching_model import Identity, vector
from .models import ReviewPlan, TargetSchema
from .parsers import MAX_BYTES, parse_file


@dataclass
class MatchingCase:
    case: object
    dataset: object
    schema: TargetSchema
    labels: Labels
    profile: dict
    identity: Identity


def read_case(root: Path, case):
    source = artifact_bytes(root, case.source, MAX_BYTES)
    schema = TargetSchema.model_validate(strict_json(artifact_bytes(root, case.schema_file, 2 * 1024 * 1024)))
    labels = Labels.model_validate(strict_json(artifact_bytes(root, case.labels, 20 * 1024 * 1024)))
    dataset = parse_file(case.source.path, source, "source_1")
    if len(labels.fields) != len(dataset.fields) or {f.source for f in labels.fields} != set(dataset.fields):
        raise ValueError(f"{case.id}: label every parsed field exactly once")
    if len(labels.rows) != len(dataset.records) or {r.row for r in labels.rows} != set(range(1, len(dataset.records) + 1)):
        raise ValueError(f"{case.id}: label every parsed row exactly once")
    if len(dataset.fields) * len(schema.fields) > 25_000:
        raise ValueError("At most 25,000 candidate pairs per case")
    plan = ReviewPlan.model_validate({"schema": schema.model_dump(), "reviewed": True,
        "mappings": [{"dataset_id": dataset.id, "source": f.source, "target": f.target, "confirmed": True} for f in labels.fields]})
    validate_plan([dataset], plan)
    identity = Identity(case_id=case.id, source_group=case.source_group, source_sha256=case.source.sha256,
        schema_sha256=case.schema_file.sha256, labels_sha256=case.labels.sha256, data_kind=case.data_kind)
    return MatchingCase(case, dataset, schema, labels, profile_dataset(dataset), identity)


def collect(root, cases):
    result, pairs, records, fields = [], 0, 0, 0
    for case in cases:
        item = read_case(root, case)
        pairs += len(item.dataset.fields) * len(item.schema.fields)
        records += len(item.dataset.records)
        fields += len(item.dataset.fields)
        if pairs > 50_000 or records > 100_000 or fields > 10_000:
            raise ValueError("Model experiment exceeds 50,000 candidate pairs, 100,000 records or 10,000 fields")
        result.append(item)
    return result


def training_pairs(cases):
    x, y = [], []
    for case in cases:
        labels = {f.source: f.target for f in case.labels.fields}
        for profile in case.profile["fields"]:
            for candidate in rank_candidates(profile, case.schema):
                x.append(vector(candidate))
                y.append(int(candidate["target"] == labels[profile["source"]]))
    return x, y


def field_rows(case, suggestions, method):
    truth = {f.source: f for f in case.labels.fields}
    inferred = {f["source"]: f["inferred_type"] for f in case.profile["fields"]}
    return [{"case_id": case.case.id, "source_group": case.case.source_group, "domain": case.case.domain,
        "split": case.case.split, "source_sha256": case.identity.source_sha256,
        "method": method, "source_field": item["source"], "expected_target": truth[item["source"]].target,
        "predicted_target": item["target"], "expected_type": truth[item["source"]].inferred_type,
        "inferred_type": inferred[item["source"]], "score": item["score"], "review_required": item["review_required"],
        "confirmed": item["confirmed"], "top_candidates": [c["target"] for c in item["candidates"]]} for item in suggestions]


def metrics(rows):
    result = mapping_metrics(rows)
    true = sum(r["expected_target"] is not None for r in rows)
    predicted = sum(r["predicted_target"] is not None for r in rows)
    correct = sum(r["predicted_target"] is not None and r["predicted_target"] == r["expected_target"] for r in rows)
    result.update(precision=ratio(correct, predicted), recall=ratio(correct, true),
        f1=ratio(2 * correct, predicted + true),
        recall_at_3=ratio(sum(r["expected_target"] is not None and r["expected_target"] in r["top_candidates"] for r in rows), true))
    return result


def ensure_unseen(cases, identities, label):
    groups = {i.source_group for i in identities}
    hashes = {i.source_sha256 for i in identities}
    if any(c.identity.source_group in groups or c.identity.source_sha256 in hashes for c in cases):
        raise ValueError(f"Evaluation overlaps {label} source groups or bytes; use independent source families")


def source_summary(cases):
    return {"cases": len(cases), "source_groups": len({c.case.source_group for c in cases}),
        "fields": sum(len(c.dataset.fields) for c in cases), "records": sum(len(c.dataset.records) for c in cases),
        "data_kinds": dict(Counter(c.case.data_kind for c in cases))}
