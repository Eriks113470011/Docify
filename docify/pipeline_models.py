from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from .models import MergePlan


class Destination(BaseModel):
    model_config = ConfigDict(extra="forbid")
    database: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,63}$")
    collection: str = Field(pattern=r"^[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,119}$")


class ColumnSignature(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    observed_types: list[str]


class RoleSignature(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role_id: str
    file_hint: str
    format: str
    columns: list[ColumnSignature] = Field(max_length=500)


class Pipeline(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[a-f0-9]{32}$")
    name: str = Field(min_length=1, max_length=100)
    version: int = Field(ge=1)
    destination: Destination
    plan: MergePlan
    roles: list[RoleSignature] = Field(min_length=1, max_length=10)
    created_at: str
    updated_at: str


class SavePipelineRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    preview_id: str
    name: str = Field(min_length=1, max_length=100)
    destination: Destination
    pipeline_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    expected_version: int | None = Field(default=None, ge=1)


class ApplyPipelineRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1)
    bindings: dict[str, str] = Field(max_length=10)
    ignored_datasets: list[str] = Field(default_factory=list, max_length=10)
    column_replacements: dict[str, dict[str, str]] = Field(default_factory=dict, max_length=10)
    confirmed_bindings: bool = False
    acknowledged_drift: bool = False


class CompareRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    preview_id: str
    destination: Destination


class RestorePipelineRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1)
    confirm_restore: bool = False


class ImportPipelineFileRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=100)
    destination: Destination
    fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    confirm_rules: bool = False
