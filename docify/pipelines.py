"""Local pipeline definitions contain schemas and headers, never rows or URIs."""
from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import uuid
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

from .inference import canonical, profile_dataset
from .models import MergePlan
from .pipeline_models import ApplyPipelineRequest, Destination, Pipeline, RoleSignature, ColumnSignature

STORE_LOCK = threading.RLock()


class PipelineConflict(ValueError):
    pass


def state_directory():
    return Path(os.getenv("DOCIFY_STATE_DIR", str(Path.cwd() / "docify_state"))).expanduser().resolve() / "pipelines"


def _path(pipeline_id):
    if not re.fullmatch(r"[a-f0-9]{32}", pipeline_id):
        raise ValueError("Invalid pipeline identifier")
    return state_directory() / (pipeline_id + ".json")


def get_pipeline(pipeline_id):
    with STORE_LOCK:
        path = _path(pipeline_id)
        if not path.is_file():
            raise FileNotFoundError("Saved pipeline was not found")
        return Pipeline.model_validate_json(path.read_text(encoding="utf-8"))


def list_pipelines():
    root = state_directory()
    if not root.is_dir():
        return []
    result = []
    with STORE_LOCK:
        for path in sorted(root.glob("*.json")):
            if not re.fullmatch(r"[a-f0-9]{32}\.json", path.name):
                continue
            pipeline = Pipeline.model_validate_json(path.read_text(encoding="utf-8"))
            result.append({"id": pipeline.id, "name": pipeline.name, "version": pipeline.version,
                           "destination": pipeline.destination.model_dump(), "updated_at": pipeline.updated_at})
    return sorted(result, key=lambda p: (p["name"].casefold(), p["id"]))


def save_pipeline(preview, datasets, name, destination, pipeline_id=None, expected_version=None):
    if preview.get("mode") != "merge" or "merge_plan" not in preview:
        raise ValueError("Validate a merge workflow before saving a pipeline")
    if preview["summary"].get("unresolved_conflicts"):
        raise ValueError("Resolve or reject every conflict before saving the workflow")
    name = name.strip()
    if not name:
        raise ValueError("Enter a pipeline name")
    draft = MergePlan.model_validate(preview["merge_plan"])
    dataset_lookup = {d.id: d for d in datasets}
    role_ids = {s.dataset_id: f"role_{i}" for i, s in enumerate(draft.sources, 1)}
    roles = []
    for source in draft.sources:
        dataset = dataset_lookup[source.dataset_id]
        profile = profile_dataset(dataset)
        roles.append(RoleSignature(role_id=role_ids[source.dataset_id], file_hint=dataset.file_name, format=dataset.format,
                     columns=[ColumnSignature(name=f["source"], observed_types=sorted(f["observed_types"])) for f in profile["fields"]]))
    data = draft.model_dump(by_alias=True)
    data["main_dataset_id"] = role_ids[draft.main_dataset_id]
    data["ignored_datasets"], data["resolutions"], data["reviewed"] = [], [], False
    for source in data["sources"]:
        sid = role_ids[source["dataset_id"]]
        source["dataset_id"] = sid
        for mapping in source["mappings"]:
            mapping["dataset_id"] = sid
            mapping["confirmed"] = False
    for relation in data["relationships"]:
        relation["dataset_id"] = role_ids[relation["dataset_id"]]
    now = datetime.now(timezone.utc).isoformat()
    with STORE_LOCK:
        if pipeline_id:
            previous = get_pipeline(pipeline_id)
            if expected_version != previous.version:
                raise PipelineConflict("Pipeline changed since it was loaded; reload it before saving a new version")
            version, created = previous.version + 1, previous.created_at
        else:
            if expected_version is not None:
                raise ValueError("expected_version requires an existing pipeline_id")
            if len(list_pipelines()) >= 100:
                raise ValueError("At most 100 saved pipelines are supported")
            pipeline_id, version, created = uuid.uuid4().hex, 1, now
        pipeline = Pipeline(id=pipeline_id, name=name, version=version, destination=Destination.model_validate(destination),
                            plan=MergePlan.model_validate(data), roles=roles, created_at=created, updated_at=now)
        path = _path(pipeline_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(prefix=".pipeline-", dir=path.parent)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                stream.write(pipeline.model_dump_json(by_alias=True, indent=2))
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            Path(temporary).unlink(missing_ok=True)
    return pipeline


def _score(role, profile):
    old = {canonical(c.name): set(c.observed_types) for c in role.columns}
    new = {canonical(c["source"]): set(c["observed_types"]) for c in profile["fields"]}
    shared = set(old) & set(new)
    headers = len(shared) / max(1, len(set(old) | set(new)))
    kinds = sum(bool(old[k] & new[k]) or not old[k] or not new[k] for k in shared) / max(1, len(shared))
    return round(.85 * headers + .15 * kinds, 4)


def match_roles(pipeline, datasets):
    profiles = [profile_dataset(d) for d in datasets]
    scores = [[_score(role, p) for p in profiles] for role in pipeline.roles]

    @lru_cache(None)
    def assign(i, used):
        if i == len(scores):
            return 0, ()
        tail, choices = assign(i + 1, used)
        best = (tail, (None,) + choices)
        for j, score in enumerate(scores[i]):
            if used & (1 << j) or score < .3:
                continue
            tail, choices = assign(i + 1, used | (1 << j))
            if score + tail > best[0]:
                best = (score + tail, (j,) + choices)
        return best

    _, assignments = assign(0, 0)
    matches = []
    for i, role in enumerate(pipeline.roles):
        j = assignments[i]
        score = scores[i][j] if j is not None else 0
        alternative = max((s for k, s in enumerate(scores[i]) if k != j), default=0)
        matches.append({"role_id": role.role_id, "file_hint": role.file_hint,
                        "dataset_id": profiles[j]["id"] if j is not None else None, "score": score,
                        "needs_review": j is None or score < .7 or score - alternative < .12,
                        "candidates": sorted([{"dataset_id": p["id"], "file_name": p["file_name"], "score": s}
                                               for p, s in zip(profiles, scores[i])], key=lambda c: -c["score"])})
    return matches


def bind_pipeline(pipeline, datasets, request: ApplyPipelineRequest, *, require_ack=True):
    if request.expected_version != pipeline.version:
        raise PipelineConflict("Pipeline changed; reload its current version")
    role_ids = {r.role_id for r in pipeline.roles}
    available = {d.id: d for d in datasets}
    if set(request.bindings) != role_ids or not set(request.bindings.values()) <= set(available):
        raise ValueError("Choose an uploaded dataset for every saved role")
    if len(set(request.bindings.values())) != len(role_ids):
        raise ValueError("Each dataset can fill only one saved role")
    ignored = set(request.ignored_datasets)
    if len(ignored) != len(request.ignored_datasets) or ignored & set(request.bindings.values()) or ignored | set(request.bindings.values()) != set(available):
        raise ValueError("Explicitly ignore every unassigned upload, or assign it to a role")
    if set(request.column_replacements) - role_ids:
        raise ValueError("Column replacements contain an unknown role")
    draft = pipeline.plan.model_dump(by_alias=True)
    signatures = {r.role_id: r for r in pipeline.roles}
    relations = {r["dataset_id"]: r for r in draft["relationships"]}
    drift = []
    for source in draft["sources"]:
        rid = source["dataset_id"]
        dataset = available[request.bindings[rid]]
        profile = profile_dataset(dataset)
        current = {f["source"]: f for f in profile["fields"]}
        old = {c.name: c for c in signatures[rid].columns}
        replacements = request.column_replacements.get(rid, {})
        if set(replacements) - set(old) or not set(replacements.values()) <= set(current):
            raise ValueError("Column replacements must connect saved headers to current uploaded headers")
        mandatory = {f["name"] for f in source["schema"]["fields"] if f["required"]}
        if rid in relations:
            mandatory.add(relations[rid]["foreign_key"])
            if relations[rid]["child_key"]:
                mandatory.add(relations[rid]["child_key"])
        mappings, used = [], set()
        for mapping in source["mappings"]:
            original = mapping["source"]
            actual = replacements.get(original, original)
            if actual not in current:
                blocking = mapping["target"] in mandatory
                candidates = [name for name in current if canonical(name) == canonical(original)]
                drift.append({"role_id": rid, "code": "missing_column", "field": original,
                              "blocking": blocking, "message": "Required mapped column is missing" if blocking else "Saved column is absent; optional output will be omitted",
                              "suggested_replacements": candidates})
                continue
            if actual in used:
                raise ValueError("Several saved columns would use the same uploaded column; review replacements")
            used.add(actual)
            if actual != original:
                drift.append({"role_id": rid, "code": "renamed_column", "field": original, "new_field": actual,
                              "blocking": False, "message": "Explicit column replacement will be used"})
            baseline = set(old[original].observed_types)
            observed = set(current[actual]["observed_types"])
            if baseline != observed:
                drift.append({"role_id": rid, "code": "changed_types", "field": actual, "blocking": False,
                              "before": sorted(baseline), "after": sorted(observed),
                              "message": "Observed value types changed; saved conversion and validation rules still apply"})
            mappings.append({**mapping, "dataset_id": dataset.id, "source": actual, "confirmed": bool(mapping["target"])})
        for name in current:
            if name not in used:
                mappings.append({"dataset_id": dataset.id, "source": name, "target": None, "confirmed": False})
                drift.append({"role_id": rid, "code": "added_column", "field": name, "blocking": False,
                              "message": "New column starts explicitly skipped; map it in the dataset editor if needed"})
        if dataset.format != signatures[rid].format:
            drift.append({"role_id": rid, "code": "changed_format", "field": "*", "blocking": False,
                          "message": "Source file format changed; headers and reviewed rules determine the mapping"})
        source["dataset_id"], source["mappings"] = dataset.id, mappings
    draft["main_dataset_id"] = request.bindings[draft["main_dataset_id"]]
    draft["ignored_datasets"] = request.ignored_datasets
    for relation in draft["relationships"]:
        relation["dataset_id"] = request.bindings[relation["dataset_id"]]
    draft["reviewed"], draft["resolutions"] = False, []
    if require_ack:
        if not request.confirmed_bindings:
            raise ValueError("Confirm the dataset-role assignments before applying this pipeline")
        if any(item["blocking"] for item in drift):
            raise ValueError("Required saved columns are missing; choose column replacements before applying the pipeline")
        if drift and not request.acknowledged_drift:
            raise ValueError("Review and acknowledge input changes before applying this pipeline")
    return {"merge_plan": draft, "drift": drift, "destination": pipeline.destination.model_dump(),
            "pipeline": {"id": pipeline.id, "name": pipeline.name, "version": pipeline.version}}
