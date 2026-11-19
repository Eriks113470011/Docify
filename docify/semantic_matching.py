"""Semantic column-pair features and bounded JSON classifier; no production hooks."""
from __future__ import annotations

import hashlib
import math
from pathlib import Path
import re
from typing import Literal
import unicodedata

from pydantic import Field, field_validator, model_validator

from .evaluation import StrictModel, strict_json
from .matching_model import FEATURES, MAX_MODEL_BYTES, Identity, digest, vector
from .semantic_encoder import MAX_CHARS, MAX_DOCUMENTS, MiniLMEncoder, encoder_identity
from .wdc_data import candidates, implementation_hash, parse_table

SEMANTIC_KINDS = ("semantic", "semantic-rules")
SEMANTIC_FEATURES = ("header_embedding_cosine", "values_embedding_cosine", "context_embedding_cosine",
    "source_header_target_values_embedding_cosine", "source_values_target_header_embedding_cosine")


def feature_names(kind):
    if kind not in SEMANTIC_KINDS:
        raise ValueError("Unsupported semantic matcher")
    return list((*FEATURES, *SEMANTIC_FEATURES) if kind == "semantic-rules" else SEMANTIC_FEATURES)


def semantic_feature_hash():
    return digest({"wdc": implementation_hash(), **{name: hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()
        for name in ("semantic_matching.py", "semantic_encoder.py", "matching_model.py", "text_matching.py")}})


class SemanticDefinition(StrictModel):
    kind: Literal["semantic", "semantic-rules"]
    features: list[str]
    feature_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    encoder: dict
    archive_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    manifest_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    coefficients: list[float] = Field(min_length=5, max_length=9)
    intercept: float = Field(ge=-1e6, le=1e6, allow_inf_nan=False)
    threshold: float = Field(ge=0, le=1, allow_inf_nan=False)
    seed: int = Field(ge=0, le=2**32 - 1)
    sklearn_version: str = Field(min_length=1, max_length=64)
    train: list[Identity] = Field(min_length=2, max_length=100)
    development: list[Identity] = Field(min_length=1, max_length=100)
    protocol: Literal["wdc-labeled-pairs-v1"]

    @model_validator(mode="after")
    def valid_definition(self):
        if self.encoder != encoder_identity():
            raise ValueError("Semantic encoder identity differs from supported pinned model")
        if self.features != feature_names(self.kind) or len(self.coefficients) != len(self.features):
            raise ValueError("Semantic feature order or coefficient dimensions differ")
        if any(not math.isfinite(c) or abs(c) > 1e6 for c in self.coefficients):
            raise ValueError("Invalid semantic coefficient")
        groups = {i.source_group for i in self.train}
        hashes = {h for i in self.train for h in (i.source_sha256, i.schema_sha256)}
        if groups & {i.source_group for i in self.development} or hashes & {h for i in self.development for h in (i.source_sha256, i.schema_sha256)}:
            raise ValueError("Semantic train/development provenance overlaps")
        return self


class SemanticModel(StrictModel):
    format: Literal["docify.semantic-pair-matcher"]
    format_version: Literal[1]
    definition: SemanticDefinition
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("format_version", mode="before")
    @classmethod
    def integer_version(cls, value):
        if type(value) is not int:
            raise ValueError("Semantic version must be an integer")
        return value


def load_semantic_model(path):
    with path.open("rb") as handle:
        raw = handle.read(MAX_MODEL_BYTES + 1)
    if len(raw) > MAX_MODEL_BYTES:
        raise ValueError("Semantic classifier exceeds 2 MiB")
    payload = strict_json(raw)
    model = SemanticModel.model_validate(payload)
    if model.sha256 != digest(payload["definition"]):
        raise ValueError("Semantic classifier checksum mismatch")
    if model.definition.feature_sha256 != semantic_feature_hash():
        raise ValueError("Semantic feature implementation changed; retrain")
    return model


def readable(value):
    text = unicodedata.normalize("NFKC", value)
    text = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", text)
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)
    return " ".join(text.replace("_", " ").split())


def column_documents(raw):
    headers, rows = parse_table(raw)
    result = []
    for index, header in enumerate(headers):
        header = readable(header[:512])
        samples, seen = [], set()
        for row in rows:
            text = readable(row[index][:160])
            if text and text not in seen:
                samples.append(text); seen.add(text)
                if len(samples) == 20:
                    break
        values = "; ".join(samples)[:4096]
        context = (f"Column: {header}. Values: {values}" if header or values else "")[:4096]
        result.append((header, values, context))
    return result


def case_documents(cases, entries):
    cache, result = {}, {}
    for case in cases:
        sides = []
        for artifact in (case.spec.source, case.spec.target):
            if artifact.sha256 not in cache:
                cache[artifact.sha256] = column_documents(entries[artifact.path])
            sides.append(cache[artifact.sha256])
        result[case.spec.table_name] = tuple(sides)
    texts = [text for sides in result.values() for side in sides for column in side for text in column]
    if len(texts) > MAX_DOCUMENTS or sum(map(len, texts)) > MAX_CHARS:
        raise ValueError("Semantic corpus exceeds bounded document/text budget")
    return result, texts


def cosine(left, right):
    if len(left) != 384 or len(right) != 384 or any(not math.isfinite(v) for v in (*left, *right)):
        raise ValueError("Invalid semantic embedding dimensions or values")
    return max(-1., min(1., math.fsum(a * b for a, b in zip(left, right))))


def feature_matrices(cases, documents, embeddings, kind):
    feature_names(kind)
    result = {}
    for case in cases:
        left, right = documents[case.spec.table_name]
        rules = candidates(case) if kind == "semantic-rules" else None
        pairs = {}
        for i, (lh, lv, lc) in enumerate(left):
            for j, (rh, rv, rc) in enumerate(right):
                values = [cosine(embeddings[a], embeddings[b]) for a, b in ((lh, rh), (lv, rv), (lc, rc), (lh, rv), (lv, rh))]
                pairs[i, j] = [*vector(rules[i, j]), *values] if rules is not None else values
        result[case.spec.table_name] = pairs
    return result


def classifier_scores(features, coefficients, intercept):
    # Semantic cosines may be negative; the lexical scorer's range check is 0..1.
    def probability(values):
        if len(values) != len(coefficients) or any(not math.isfinite(v) or not -1 <= v <= 1 for v in values):
            raise ValueError("Invalid semantic classifier features")
        value = intercept + math.fsum(c * v for c, v in zip(coefficients, values))
        return 1 / (1 + math.exp(-value)) if value >= 0 else math.exp(value) / (1 + math.exp(value))
    return {name: {key: probability(values) for key, values in pairs.items()} for name, pairs in features.items()}


def semantic_scores(cases, entries, definition, encoder_path, details=None):
    if encoder_path is None:
        raise ValueError("Semantic evaluation requires --encoder pointing to prepare-encoder output")
    documents, texts = case_documents(cases, entries)
    encoder = MiniLMEncoder(encoder_path)
    embeddings = encoder.encode(texts)
    features = feature_matrices(cases, documents, embeddings, definition.kind)
    result = classifier_scores(features, definition.coefficients, definition.intercept)
    if details is not None:
        details.update(encoder.details)
    return result
