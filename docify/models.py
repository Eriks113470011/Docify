from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator, model_serializer

DataType = Literal["string", "integer", "number", "boolean", "date", "object", "array"]


class FieldSpec(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    type: DataType = "string"
    required: bool = False
    nullable: bool = True
    aliases: list[str] = Field(default_factory=list, max_length=30)
    date_format: Literal["iso", "mdy", "dmy"] = "iso"
    minimum: float | None = None
    maximum: float | None = None
    choices: list[str | int | float | bool] | None = None
    fields: list[FieldSpec] | None = Field(default=None, max_length=500)
    items: FieldSpec | None = None
    min_items: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def valid_bounds(self):
        if self.minimum is not None and self.maximum is not None and self.minimum > self.maximum:
            raise ValueError("minimum must not exceed maximum")
        if self.fields is not None:
            if self.type != "object" or len({f.name for f in self.fields}) != len(self.fields):
                raise ValueError("fields requires an object and unique nested field names")
        if self.items is not None and self.type != "array":
            raise ValueError("items is only valid for arrays")
        if self.min_items is not None and self.type != "array":
            raise ValueError("min_items is only valid for arrays")
        return self


class TargetSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fields: list[FieldSpec] = Field(min_length=1, max_length=500)
    record_key: str | None = None
    record_key_fields: list[str] = Field(default_factory=list, max_length=8)
    reject_unmapped: bool = False

    @model_validator(mode="after")
    def unique_fields_and_key(self):
        def count(fields, depth=0):
            if depth > 8:
                raise ValueError("Schema nesting exceeds eight levels")
            return sum(1 + count(f.fields or [], depth + 1) + (count([f.items], depth + 1) if f.items else 0) for f in fields)
        if count(self.fields) > 500:
            raise ValueError("At most 500 total schema fields are supported")
        names = [field.name for field in self.fields]
        if len(names) != len(set(names)):
            raise ValueError("Target field names must be unique")
        if self.record_key_fields:
            if len(self.record_key_fields) < 2 or len(set(self.record_key_fields)) != len(self.record_key_fields):
                raise ValueError("Select two to eight different fields for a composite key")
            if "docify_key" in names or self.record_key not in (None, "docify_key"):
                raise ValueError("Composite keys reserve the generated field docify_key; rename any conflicting target field")
            for name in self.record_key_fields:
                component = next((f for f in self.fields if f.name == name), None)
                if component is None or component.type not in {"string", "integer", "date"}:
                    raise ValueError("Key components must be existing string, integer or date fields")
                component.required, component.nullable = True, False
            self.record_key = "docify_key"
        elif self.record_key:
            key = next((field for field in self.fields if field.name == self.record_key), None)
            if not key or key.type not in {"string", "integer"} or not key.required or key.nullable:
                raise ValueError("record_key must name a required, non-nullable string or integer field")
        return self

    @model_serializer(mode="wrap")
    def serialize(self, handler):
        result = handler(self)
        if not self.record_key_fields:
            result.pop("record_key_fields", None)
        return result


class Mapping(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset_id: str
    source: str
    target: str | None = None
    confirmed: bool = False


class ReviewPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_: TargetSchema = Field(alias="schema")
    mappings: list[Mapping] = Field(max_length=5000)
    reviewed: bool = False


class ImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    preview_id: str
    batch_size: int = Field(default=500, ge=1, le=1000)
    confirm_write: bool = False
    comparison_id: str | None = None
    confirm_changes: bool = False
    confirm_unchecked_validation: bool = False
    confirm_unchecked_indexes: bool = False


class MergeSource(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset_id: str
    schema_: TargetSchema = Field(alias="schema")
    mappings: list[Mapping] = Field(max_length=5000)


class Relationship(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset_id: str
    foreign_key: str
    target: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    cardinality: Literal["one", "many"] = "one"
    required: bool = False
    child_key: str | None = None
    duplicate_policy: Literal["review", "drop_exact"] = "review"


class MergeResolution(BaseModel):
    model_config = ConfigDict(extra="forbid")
    conflict_id: str
    source_id: str | None = None
    reject: bool = False

    @model_validator(mode="after")
    def one_choice(self):
        if bool(self.source_id) == self.reject:
            raise ValueError("Choose a candidate source_id or reject this root document")
        return self


class PhysicalLayoutPolicy(BaseModel):
    model_config = ConfigDict(extra="forbid")
    layout: Literal["flat", "grouped"]
    group_fields: list[str] = Field(min_length=1, max_length=3)
    source_key: str
    key_fields: list[str] = Field(default_factory=list, max_length=8)
    update_field: str | None = None
    read_group_fields: list[str] = Field(default_factory=list, max_length=3)

    @model_serializer(mode="wrap")
    def serialize(self, handler):
        result = handler(self)
        if not self.read_group_fields:
            result.pop("read_group_fields", None)
        return result


class MergePlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    main_dataset_id: str
    sources: list[MergeSource] = Field(min_length=1, max_length=10)
    relationships: list[Relationship] = Field(default_factory=list, max_length=9)
    ignored_datasets: list[str] = Field(default_factory=list, max_length=9)
    main_duplicate_policy: Literal["review", "drop_exact"] = "review"
    resolutions: list[MergeResolution] = Field(default_factory=list, max_length=25000)
    reviewed: bool = False
    assembly: Literal["relationships", "append"] = "relationships"
    physical_layout: PhysicalLayoutPolicy | None = None

    @model_serializer(mode="wrap")
    def serialize(self, handler):
        result = handler(self)
        if self.physical_layout is None:
            result.pop("physical_layout", None)
        if self.assembly == "relationships":
            result.pop("assembly", None)
        return result


@dataclass
class SourceRecord:
    dataset_id: str
    file_name: str
    location: str
    raw: dict[str, Any]
    values: dict[str, Any]

    @property
    def source(self):
        return {"dataset_id": self.dataset_id, "file_name": self.file_name, "location": self.location}


@dataclass
class Dataset:
    id: str
    file_name: str
    format: str
    records: list[SourceRecord]

    @property
    def fields(self):
        return list(dict.fromkeys(key for record in self.records for key in record.values))
