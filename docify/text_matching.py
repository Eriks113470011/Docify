"""Bounded lexical NLP pair models; portable inference uses no ML libraries."""
from __future__ import annotations

from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import re
from typing import Literal
import unicodedata

from pydantic import Field, field_validator, model_validator

from .evaluation import StrictModel, strict_json
from .matching_model import FEATURES, MAX_MODEL_BYTES, Identity, digest, vector
from .wdc_data import candidates, implementation_hash, parse_table

TEXT_KINDS = ("tfidf", "tfidf-rules", "tfidf-headers")
TEXT_FEATURES = ("header_word_cosine", "header_char_cosine", "values_word_cosine", "values_char_cosine",
                 "source_header_target_values_cosine", "source_values_target_header_cosine")
MAX_TERMS = 4096
MAX_TEXT = 4096
MAX_SAMPLES = 20
MAX_VALUE_CHARS = 160
MAX_DOCUMENTS = 10_000
MAX_CORPUS_CHARS = 8 * 1024 * 1024


def feature_names(kind):
    if kind not in TEXT_KINDS:
        raise ValueError("Unknown text matcher")
    return list(TEXT_FEATURES[:2] if kind == "tfidf-headers" else (*FEATURES, *TEXT_FEATURES) if kind == "tfidf-rules" else TEXT_FEATURES)


def text_feature_hash():
    return digest({"wdc_features": implementation_hash(),
        "text_matching.py": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "matching_model.py": hashlib.sha256(Path(__file__).with_name("matching_model.py").read_bytes()).hexdigest()})


def normalize_text(value):
    text = unicodedata.normalize("NFKC", value)
    text = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", text)
    text = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", text)
    text = re.sub(r"[^\w]+", " ", text.replace("_", " ").casefold())
    return " ".join(text.split())[:MAX_TEXT]


def terms(text, analyzer):
    if analyzer == "word":
        words = re.findall(r"(?u)\b\w+\b", text)
        return words + [" ".join(pair) for pair in zip(words, words[1:])]
    if analyzer != "char_wb":
        raise ValueError("Unsupported text analyzer")
    result = []
    for word in text.split():
        padded = " " + word + " "
        for size in (3, 4, 5):
            if len(padded) <= size:
                result.append(padded)
                break
            result.extend(padded[i:i + size] for i in range(len(padded) - size + 1))
    return result


class TfidfState(StrictModel):
    analyzer: Literal["word", "char_wb"]
    terms: list[str] = Field(min_length=1, max_length=MAX_TERMS)
    idf: list[float] = Field(min_length=1, max_length=MAX_TERMS)

    @model_validator(mode="after")
    def valid_vocabulary(self):
        if len(self.terms) != len(self.idf) or len(set(self.terms)) != len(self.terms):
            raise ValueError("Text terms and IDF must be unique, aligned and equally sized")
        if any(not term or len(term) > (5 if self.analyzer == "char_wb" else MAX_TEXT) for term in self.terms):
            raise ValueError("Invalid text vocabulary term")
        if any(not math.isfinite(value) or not 1 <= value <= 32 for value in self.idf):
            raise ValueError("Invalid finite IDF weight")
        return self


class TextDefinition(StrictModel):
    kind: Literal["tfidf", "tfidf-rules", "tfidf-headers"]
    features: list[str]
    feature_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    archive_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    manifest_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    word: TfidfState
    character: TfidfState
    coefficients: list[float] = Field(min_length=2, max_length=10)
    intercept: float = Field(ge=-1e6, le=1e6, allow_inf_nan=False)
    threshold: float = Field(ge=0, le=1, allow_inf_nan=False)
    seed: int = Field(ge=0, le=2**32 - 1)
    sklearn_version: str = Field(min_length=1, max_length=64)
    train: list[Identity] = Field(min_length=2, max_length=100)
    development: list[Identity] = Field(min_length=1, max_length=100)
    protocol: Literal["wdc-labeled-pairs-v1"]

    @model_validator(mode="after")
    def valid_definition(self):
        if self.features != feature_names(self.kind) or len(self.coefficients) != len(self.features):
            raise ValueError("Text feature order or coefficient dimensions differ")
        if self.word.analyzer != "word" or self.character.analyzer != "char_wb":
            raise ValueError("Incorrect text analyzer roles")
        if any(not math.isfinite(v) or abs(v) > 1e6 for v in self.coefficients):
            raise ValueError("Invalid text coefficient")
        groups = {i.source_group for i in self.train}
        hashes = {h for i in self.train for h in (i.source_sha256, i.schema_sha256)}
        if (groups & {i.source_group for i in self.development} or hashes &
                {h for i in self.development for h in (i.source_sha256, i.schema_sha256)}):
            raise ValueError("Text training/development provenance overlaps")
        return self


class TextModel(StrictModel):
    format: Literal["docify.text-pair-matcher"]
    format_version: Literal[1]
    definition: TextDefinition
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("format_version", mode="before")
    @classmethod
    def integer_version(cls, value):
        if type(value) is not int:
            raise ValueError("Text model version must be an integer")
        return value


def load_text_model(path):
    with path.open("rb") as handle:
        raw = handle.read(MAX_MODEL_BYTES + 1)
    if len(raw) > MAX_MODEL_BYTES:
        raise ValueError("Text model exceeds 2 MiB")
    payload = strict_json(raw)
    model = TextModel.model_validate(payload)
    if model.sha256 != digest(payload["definition"]):
        raise ValueError("Text model checksum mismatch")
    if model.definition.feature_sha256 != text_feature_hash():
        raise ValueError("Text feature implementation changed; retrain")
    return model


def column_documents(raw, *, include_values):
    headers, rows = parse_table(raw)
    result = []
    for index, header in enumerate(headers):
        samples = []
        if include_values:
            seen = set()
            for row in rows:
                text = normalize_text(row[index].strip()[:MAX_VALUE_CHARS])
                if text and text not in seen:
                    seen.add(text); samples.append(text)
                    if len(samples) == MAX_SAMPLES:
                        break
        result.append((normalize_text(header[:512]), " ".join(samples)[:MAX_TEXT]))
    return result


def case_documents(cases, entries, kind):
    cache = {}
    result = {}
    for case in cases:
        sides = []
        for artifact in (case.spec.source, case.spec.target):
            if artifact.sha256 not in cache:
                cache[artifact.sha256] = column_documents(entries[artifact.path], include_values=kind != "tfidf-headers")
            sides.append(cache[artifact.sha256])
        result[case.spec.table_name] = tuple(sides)
    fit_documents(result, kind)
    return result


def fit_documents(documents, kind):
    result = [text for sides in documents.values() for columns in sides for header, values in columns
        for text in ((header,) if kind == "tfidf-headers" else (header, values))]
    check_text_budget(result)
    return result


def check_text_budget(texts):
    if len(texts) > MAX_DOCUMENTS or sum(map(len, texts)) > MAX_CORPUS_CHARS:
        raise ValueError("Text corpus exceeds 10,000 documents or 8 MiB characters")


class PortableTfidf:
    def __init__(self, state):
        self.state = state
        self.vocabulary = {term: (index, weight) for index, (term, weight) in enumerate(zip(state.terms, state.idf))}

    def transform(self, text):
        if len(text) > MAX_TEXT:
            raise ValueError("Text document exceeds 4,096 characters")
        counts = Counter(terms(text, self.state.analyzer))
        result = {self.vocabulary[term][0]: (1 + math.log(count)) * self.vocabulary[term][1]
            for term, count in counts.items() if term in self.vocabulary}
        norm = math.sqrt(math.fsum(value * value for value in result.values()))
        return {index: value / norm for index, value in result.items()} if norm else {}


def cosine(left, right):
    if len(left) > len(right):
        left, right = right, left
    return min(1., max(0., math.fsum(value * right.get(index, 0.) for index, value in left.items())))


def encoded_columns(documents, transform_word, transform_character):
    return [(transform_word(header), transform_character(header), transform_word(values), transform_character(values))
        for header, values in documents]


def text_vector(left, right, kind):
    result = [cosine(left[0], right[0]), cosine(left[1], right[1])]
    if kind != "tfidf-headers":
        result += [cosine(left[2], right[2]), cosine(left[3], right[3]), cosine(left[0], right[2]), cosine(left[2], right[0])]
    return result


def feature_matrices(cases, documents, kind, transform_word, transform_character):
    result = {}
    cache = {}
    def encode(text, mode):
        key = mode, text
        if key not in cache:
            cache[key] = (transform_word if mode == "word" else transform_character)(text)
        return cache[key]
    for case in cases:
        left_docs, right_docs = documents[case.spec.table_name]
        left = encoded_columns(left_docs, lambda t: encode(t, "word"), lambda t: encode(t, "char"))
        right = encoded_columns(right_docs, lambda t: encode(t, "word"), lambda t: encode(t, "char"))
        rules = candidates(case) if kind == "tfidf-rules" else None
        result[case.spec.table_name] = {(i, j): (vector(rules[i, j]) if rules else []) + text_vector(a, b, kind)
            for i, a in enumerate(left) for j, b in enumerate(right)}
    return result


def linear_score(coefficients, intercept, values):
    if len(coefficients) != len(values) or any(type(v) not in (int, float) or not math.isfinite(v) or not 0 <= v <= 1 for v in values):
        raise ValueError("Invalid text matcher feature vector")
    raw = intercept + math.fsum(c * v for c, v in zip(coefficients, values))
    value = math.exp(-abs(raw))
    return 1 / (1 + value) if raw >= 0 else value / (1 + value)


def text_scores(cases, entries, definition):
    documents = case_documents(cases, entries, definition.kind)
    word, character = PortableTfidf(definition.word), PortableTfidf(definition.character)
    features = feature_matrices(cases, documents, definition.kind, word.transform, character.transform)
    return {name: {key: linear_score(definition.coefficients, definition.intercept, value) for key, value in pairs.items()}
        for name, pairs in features.items()}
