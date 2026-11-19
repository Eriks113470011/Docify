"""Bounded JSON matchers. Inference does not load pickle or require scikit-learn."""
from __future__ import annotations

from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import struct
from typing import Literal

from pydantic import Field, field_validator, model_validator

from .evaluation import StrictModel, strict_json
from .inference import rank_candidates

FEATURES = ("name_similarity", "token_overlap", "type_compatibility", "value_pattern")
MAX_MODEL_BYTES = 2 * 1024 * 1024


def feature_hash():
    return hashlib.sha256(Path(__file__).with_name("inference.py").read_bytes()).hexdigest()


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode()).hexdigest()


class Identity(StrictModel):
    case_id: str = Field(min_length=1, max_length=64)
    source_group: str = Field(min_length=1, max_length=128)
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    schema_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    labels_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    data_kind: Literal["synthetic", "real"]


class Node(StrictModel):
    left: int = Field(ge=-1, le=30)
    right: int = Field(ge=-1, le=30)
    feature: int = Field(ge=-2, le=3)
    threshold: float = Field(ge=-2, le=1, allow_inf_nan=False)
    value: float = Field(ge=-1e6, le=1e6, allow_inf_nan=False)


class Parameters(StrictModel):
    kind: Literal["logistic", "gradient-boosting"]
    coefficients: list[float] | None = Field(default=None, min_length=4, max_length=4)
    intercept: float = Field(default=0.0, ge=-1e6, le=1e6, allow_inf_nan=False)
    learning_rate: float = Field(default=1.0, gt=0, le=1, allow_inf_nan=False)
    trees: list[list[Node]] | None = Field(default=None, min_length=1, max_length=100)

    @model_validator(mode="after")
    def valid_representation(self):
        if self.kind == "logistic":
            if self.coefficients is None or self.trees is not None:
                raise ValueError("Logistic matcher requires four coefficients and no trees")
            if any(not math.isfinite(v) or abs(v) > 1e6 for v in self.coefficients):
                raise ValueError("Invalid logistic coefficient")
        else:
            if self.coefficients is not None or self.trees is None or self.intercept != 0:
                raise ValueError("Boosted matcher requires zero initial score and trees only")
            for tree in self.trees:
                if not 1 <= len(tree) <= 31:
                    raise ValueError("Tree exceeds 31 nodes")
                seen = set()
                def visit(index, depth):
                    if index in seen or not 0 <= index < len(tree) or depth > 4:
                        raise ValueError("Invalid, shared, cyclic or too-deep tree node")
                    seen.add(index)
                    node = tree[index]
                    if node.left == node.right == -1:
                        if node.feature != -2:
                            raise ValueError("Leaf feature must be -2")
                    else:
                        if not 0 <= node.feature < len(FEATURES) or not 0 <= node.threshold <= 1:
                            raise ValueError("Invalid decision node")
                        visit(node.left, depth + 1)
                        visit(node.right, depth + 1)
                visit(0, 0)
                if len(seen) != len(tree):
                    raise ValueError("Unreachable tree node")
        return self


class Policy(StrictModel):
    threshold: float = Field(ge=0, le=1, allow_inf_nan=False)
    margin: float = Field(default=0.12, ge=0, le=1, allow_inf_nan=False)
    review_only: bool = False


class Provenance(StrictModel):
    manifest_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    seed: int = Field(ge=0, le=2**32 - 1)
    sklearn_version: str = Field(min_length=1, max_length=64)
    minimum_precision: float = Field(gt=0, le=1, allow_inf_nan=False)
    train: list[Identity] = Field(min_length=1, max_length=100)
    development: list[Identity] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def disjoint_sources(self):
        groups = {i.source_group for i in self.train}
        hashes = {i.source_sha256 for i in self.train}
        if groups & {i.source_group for i in self.development} or hashes & {i.source_sha256 for i in self.development}:
            raise ValueError("Training and development provenance overlap")
        return self


class Definition(StrictModel):
    features: list[str]
    feature_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    parameters: Parameters
    policy: Policy
    provenance: Provenance

    @field_validator("features")
    @classmethod
    def feature_order(cls, values):
        if values != list(FEATURES):
            raise ValueError("Unsupported feature names/order")
        return values


class ModelFile(StrictModel):
    format: Literal["docify.matcher"]
    format_version: Literal[1]
    definition: Definition
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("format_version", mode="before")
    @classmethod
    def integer_version(cls, value):
        if type(value) is not int:
            raise ValueError("Model version must be an integer")
        return value


def seal(definition: Definition):
    return ModelFile(format="docify.matcher", format_version=1, definition=definition,
                     sha256=digest(definition.model_dump())).model_dump()


def load_model(path: Path) -> ModelFile:
    with path.open("rb") as handle:
        raw = handle.read(MAX_MODEL_BYTES + 1)
    if len(raw) > MAX_MODEL_BYTES:
        raise ValueError("Matcher JSON exceeds 2 MiB")
    payload = strict_json(raw)
    model = ModelFile.model_validate(payload)
    if model.sha256 != digest(payload["definition"]):
        raise ValueError("Matcher checksum mismatch")
    if model.definition.feature_sha256 != feature_hash():
        raise ValueError("Matcher feature implementation changed; retrain using this Docify version")
    return model


def vector(candidate):
    values = [candidate[name] for name in FEATURES]
    if any(type(v) not in (int, float) or not math.isfinite(v) or not 0 <= v <= 1 for v in values):
        raise ValueError("Matcher features must be finite numbers between zero and one")
    return values


def score(parameters: Parameters, values):
    if len(values) != 4 or any(type(v) not in (int, float) or not math.isfinite(v) or not 0 <= v <= 1 for v in values):
        raise ValueError("Invalid matcher feature vector")
    raw = parameters.intercept
    if parameters.kind == "logistic":
        raw += sum(c * v for c, v in zip(parameters.coefficients, values))
    else:
        # sklearn tree prediction casts inputs to float32. Preserve its boundary behavior.
        values = [struct.unpack("f", struct.pack("f", v))[0] for v in values]
        for tree in parameters.trees:
            node = tree[0]
            while node.left != -1:
                node = tree[node.left if values[node.feature] <= node.threshold else node.right]
            raw += parameters.learning_rate * node.value
    if raw >= 0:
        return 1 / (1 + math.exp(-raw))
    value = math.exp(raw)
    return value / (1 + value)


def predict_mappings(profiles, schema, definition: Definition, *, score_cache=None):
    """Standard suggestion contract. Every output binding stays unconfirmed."""
    results = []
    cache = {} if score_cache is None else score_cache
    signature = digest(definition.parameters.model_dump())
    order = {field.name: index for index, field in enumerate(schema.fields)}
    for dataset in profiles:
        pending = []
        for profile in dataset["fields"]:
            candidates = rank_candidates(profile, schema)
            for candidate in candidates:
                values = tuple(vector(candidate))
                key = (signature, values)
                if key not in cache:
                    cache[key] = score(definition.parameters, values)
                candidate["score"] = cache[key]
                candidate["reason"] = "Learned four-feature score; not a calibrated probability"
            candidates.sort(key=lambda c: (-c["score"], order[c["target"]]))
            best = candidates[0]
            margin = best["score"] - (candidates[1]["score"] if len(candidates) > 1 else 0)
            policy = definition.policy
            target = best["target"] if not policy.review_only and best["score"] >= policy.threshold else None
            review = target is None or margin < policy.margin or best["type_compatibility"] < 0.7 or bool(profile["warnings"])
            pending.append({"dataset_id": dataset["id"], "source": profile["source"], "target": target,
                "score": best["score"], "review_required": review, "confirmed": False,
                "reason": best["reason"], "candidates": candidates[:3]})
        counts = Counter(item["target"] for item in pending if item["target"] is not None)
        for item in pending:
            if item["target"] is not None and counts[item["target"]] > 1:
                item["review_required"] = True
                item["reason"] = "Several source fields suggest the same target; choose one."
        results.extend(pending)
    return results
