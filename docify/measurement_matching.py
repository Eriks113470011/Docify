"""Separate portable measurement-aware model; legacy feature sources stay frozen."""
from __future__ import annotations

import hashlib
import math
from pathlib import Path
from typing import Literal

from pydantic import Field, StrictInt, model_validator

from .evaluation import StrictModel, strict_json
from .matching_model import Identity, MAX_MODEL_BYTES, digest
from .measurement_features import QUANTITY_FEATURES, UNIT_FEATURES, measurement_vector
from .text_matching import (TEXT_FEATURES, PortableTfidf, TextModel, case_documents, feature_matrices,
    linear_score, text_feature_hash)
from .wdc_data import parse_table

KINDS = ("tfidf-control", "tfidf-units", "tfidf-quantity", "tfidf-measurements")


def feature_names(kind):
    if kind not in KINDS:
        raise ValueError("Unknown measurement ablation")
    return [*TEXT_FEATURES, *(UNIT_FEATURES if kind in {"tfidf-units", "tfidf-measurements"} else ()),
        *(QUANTITY_FEATURES if kind in {"tfidf-quantity", "tfidf-measurements"} else ())]


def feature_hash():
    return digest({"legacy_text": text_feature_hash(), **{name: hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest()
        for name in ("measurement_features.py", "measurement_matching.py")}})


class MeasurementDefinition(StrictModel):
    kind: Literal["tfidf-control", "tfidf-units", "tfidf-quantity", "tfidf-measurements"]
    features: list[str]
    feature_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    base_model: TextModel
    base_file_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    archive_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    manifest_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    coefficients: list[float] = Field(min_length=6, max_length=23)
    intercept: float = Field(ge=-1e6, le=1e6, allow_inf_nan=False)
    threshold: float = Field(ge=0, le=1, allow_inf_nan=False)
    sample_rows: StrictInt = Field(ge=1, le=1000)
    seed: StrictInt = Field(ge=0, le=2**32 - 1)
    sklearn_version: str = Field(min_length=1, max_length=64)
    train: list[Identity] = Field(min_length=2, max_length=100)
    development: list[Identity] = Field(min_length=1, max_length=100)
    protocol: Literal["wdc-measurement-ablation-v1"]

    @model_validator(mode="after")
    def valid_definition(self):
        base = self.base_model
        if base.definition.kind != "tfidf" or base.sha256 != digest(base.definition.model_dump()):
            raise ValueError("Measurement models require a checksum-valid frozen TF-IDF base")
        if self.features != feature_names(self.kind) or len(self.coefficients) != len(self.features):
            raise ValueError("Measurement feature order or coefficient dimensions differ")
        if any(not math.isfinite(c) or abs(c) > 1e6 for c in self.coefficients):
            raise ValueError("Invalid measurement coefficient")
        if self.archive_sha256 != base.definition.archive_sha256 or self.train != base.definition.train or self.development != base.definition.development:
            raise ValueError("Measurement training/selection provenance differs from the frozen vocabulary base")
        return self


class MeasurementModel(StrictModel):
    format: Literal["docify.measurement-pair-matcher"]
    format_version: StrictInt = Field(ge=1, le=1)
    definition: MeasurementDefinition
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


def load_measurement_model(path):
    with Path(path).open("rb") as handle:
        raw = handle.read(MAX_MODEL_BYTES + 1)
    if len(raw) > MAX_MODEL_BYTES:
        raise ValueError("Measurement model exceeds 2 MiB")
    model = MeasurementModel.model_validate(strict_json(raw))
    if model.sha256 != digest(model.definition.model_dump()) or model.definition.feature_sha256 != feature_hash():
        raise ValueError("Measurement model checksum or feature implementation changed")
    if model.definition.base_model.definition.feature_sha256 != text_feature_hash():
        raise ValueError("Legacy TF-IDF feature implementation changed")
    return model


def measurement_matrices(cases, entries, base, kind, sample_rows):
    for case in cases:
        for artifact in (case.spec.source, case.spec.target):
            _, rows = parse_table(entries[artifact.path])
            if len(rows) > sample_rows or any(len(value) > 160 for row in rows for value in row):
                raise ValueError("Measurement models require shared capped inputs; use benchmark-external")
    documents = case_documents(cases, entries, "tfidf")
    word, character = PortableTfidf(base.definition.word), PortableTfidf(base.definition.character)
    matrices = feature_matrices(cases, documents, "tfidf", word.transform, character.transform)
    for case in cases:
        for (i, j), values in matrices[case.spec.table_name].items():
            values.extend(measurement_vector(case.left_headers[i], case.right_headers[j],
                units=kind in {"tfidf-units", "tfidf-measurements"}, quantity=kind in {"tfidf-quantity", "tfidf-measurements"}))
    return matrices


def measurement_scores(cases, entries, definition):
    matrices = measurement_matrices(cases, entries, definition.base_model, definition.kind, definition.sample_rows)
    return {name: {key: linear_score(definition.coefficients, definition.intercept, values) for key, values in pairs.items()}
        for name, pairs in matrices.items()}
