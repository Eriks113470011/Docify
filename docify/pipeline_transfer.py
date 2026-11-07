"""Portable JSON configurations. No source files, URLs or MongoDB are opened."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
import re
import threading
import time
from types import SimpleNamespace
import uuid

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .merge import build_merge_preview
from .models import MergePlan
from .pipeline_models import Destination, Pipeline, RoleSignature
from .pipeline_store import save_definition

MAX_FILE_BYTES = 2 * 1024 * 1024
REVIEW_SECONDS = 600
MAX_REVIEWS = 5
FORMATS = {"csv", "tsv", "xlsx", "json", "jsonl", "ndjson"}


class PipelineDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=100)
    destination: Destination
    plan: MergePlan
    roles: list[RoleSignature] = Field(min_length=1, max_length=10)


class BundleSource(BaseModel):
    model_config = ConfigDict(extra="forbid")
    pipeline_version: int = Field(ge=1)


class PipelineBundle(BaseModel):
    model_config = ConfigDict(extra="forbid")
    format: str
    format_version: int
    exported_from: BundleSource
    definition: PipelineDefinition
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class TransferReviewStale(ValueError):
    pass


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _digest(value):
    return hashlib.sha256(_canonical(value)).hexdigest()


def bundle_bytes(bundle):
    raw = _canonical(bundle)
    if len(raw) > MAX_FILE_BYTES: raise ValueError("This pipeline exceeds the 2 MiB portable-file limit")
    return raw


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result: raise ValueError("Pipeline JSON contains repeated property names")
        result[key] = value
    return result


def _nonfinite(value):
    raise ValueError("Pipeline JSON must use finite numbers")


def normalize_definition(definition):
    """Validate role/header wiring with the existing engine, using zero rows."""
    result = definition.model_copy(deep=True)
    plan = result.plan
    source_ids = [source.dataset_id for source in plan.sources]
    role_ids = [role.role_id for role in result.roles]
    if len(set(source_ids)) != len(source_ids) or len(set(role_ids)) != len(role_ids) or set(source_ids) != set(role_ids):
        raise ValueError("Pipeline roles must correspond one-to-one with the included source plans")
    headers = []
    for role in result.roles:
        if not role.role_id or len(role.role_id) > 64 or not role.file_hint or len(role.file_hint) > 255 or role.format not in FORMATS:
            raise ValueError("Pipeline role identifiers, file hints or source formats are unsupported")
        names = [column.name for column in role.columns]
        if not names or len(set(names)) != len(names) or any(not name or len(name) > 512 for name in names):
            raise ValueError("Each role needs unique nonempty source headers of at most 512 characters")
        if any(len(c.observed_types) > 20 or any(not t or len(t) > 64 for t in c.observed_types) for c in role.columns):
            raise ValueError("Pipeline type signatures exceed the supported metadata limits")
        # These are metadata-only objects. Neither paths nor row values are read.
        headers.append(SimpleNamespace(id=role.role_id, file_name=role.file_hint, format=role.format, fields=names, records=[]))
    if any(mapping.dataset_id != source.dataset_id for source in plan.sources for mapping in source.mappings):
        raise ValueError("Mappings must refer to their own source role")
    checked = plan.model_copy(deep=True)
    checked.reviewed = True
    checked.ignored_datasets, checked.resolutions = [], []
    for source in checked.sources:
        for mapping in source.mappings: mapping.confirmed = mapping.target is not None
    try:
        build_merge_preview(headers, checked)
    except (ValueError, KeyError, TypeError, OverflowError) as error:
        raise ValueError("The pipeline's schemas, header mappings or relationships do not form a valid reusable workflow") from error
    names = {identity: f"role_{i}" for i, identity in enumerate(source_ids, 1)}
    by_role = {role.role_id: role for role in result.roles}
    result.roles = [by_role[identity] for identity in source_ids]
    plan.main_dataset_id = names[plan.main_dataset_id]
    plan.reviewed = False
    plan.ignored_datasets, plan.resolutions = [], []
    for source in plan.sources:
        identity = source.dataset_id
        source.dataset_id = names[identity]
        for mapping in source.mappings:
            mapping.dataset_id = names[identity]
            mapping.confirmed = False
    for relation in plan.relationships: relation.dataset_id = names[relation.dataset_id]
    for role in result.roles: role.role_id = names[role.role_id]
    result.name = result.name.strip()
    if not result.name: raise ValueError("The pipeline needs a nonempty name")
    return result


def export_bundle(pipeline):
    definition = PipelineDefinition.model_validate({key: value for key, value in pipeline.model_dump(by_alias=True).items()
                                                    if key in {"name", "destination", "plan", "roles"}})
    definition = normalize_definition(definition).model_dump(by_alias=True)
    bundle = {"format": "docify.pipeline", "format_version": 1, "exported_from": {"pipeline_version": pipeline.version},
              "definition": definition, "sha256": _digest(definition)}
    bundle_bytes(bundle)
    return bundle


def read_pipeline_file(raw):
    if not raw or len(raw) > MAX_FILE_BYTES: raise ValueError("Choose a nonempty Docify pipeline JSON file no larger than 2 MiB")
    try:
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique_object, parse_constant=_nonfinite)
    except (UnicodeError, json.JSONDecodeError, RecursionError) as error:
        raise ValueError("Choose a valid UTF-8 Docify pipeline JSON file") from error
    if not isinstance(data, dict): raise ValueError("The JSON file must contain one Docify pipeline configuration")
    try: _canonical(data)
    except UnicodeError as error: raise ValueError("Pipeline JSON contains invalid Unicode text") from error
    except ValueError as error: raise ValueError("Pipeline JSON must use finite numbers") from error
    except (RecursionError, OverflowError) as error: raise ValueError("The pipeline configuration is too deeply nested or contains unsupported numbers") from error
    try:
        if "format" in data:
            if data.get("format") != "docify.pipeline" or type(data.get("format_version")) is not int or data["format_version"] != 1:
                raise ValueError("This portable pipeline format/version is not supported; export it with a compatible Docify release")
            bundle = PipelineBundle.model_validate(data)
            if not hmac.compare_digest(bundle.sha256, _digest(data["definition"])):
                raise ValueError("The portable pipeline checksum does not match its configuration; export the file again")
            definition, version, kind, checksum = bundle.definition, bundle.exported_from.pipeline_version, "bundle_v1", "verified"
        else:
            snapshot = Pipeline.model_validate(data)
            definition = PipelineDefinition.model_validate({key: data[key] for key in ("name", "destination", "plan", "roles")})
            version, kind, checksum = snapshot.version, "retained_snapshot", "not_provided"
        definition = normalize_definition(definition)
        if len(_canonical(definition.model_dump(by_alias=True))) > MAX_FILE_BYTES:
            raise ValueError("The normalized pipeline rules exceed the 2 MiB limit")
    except ValidationError as error:
        raise ValueError("The file is not a supported pipeline definition; check its schema and remove unexpected fields") from error
    except (RecursionError, OverflowError) as error:
        raise ValueError("The pipeline configuration is too deeply nested or contains unsupported numbers") from error
    return {"definition": definition, "source_version": version, "source_format": kind, "checksum": checksum,
            "fingerprint": _digest(definition.model_dump(by_alias=True))}


def _summary(definition):
    related = {r.dataset_id: r for r in definition.plan.relationships}
    sources = {source.dataset_id: source for source in definition.plan.sources}
    return [{"role_id": role.role_id, "file_hint": role.file_hint, "format": role.format, "columns": len(role.columns),
             "mapped": sum(m.target is not None for m in sources[role.role_id].mappings),
             "skipped": sum(m.target is None for m in sources[role.role_id].mappings),
             "main": role.role_id == definition.plan.main_dataset_id,
             "relationship": related[role.role_id].model_dump() if role.role_id in related else None} for role in definition.roles]


class TransferReviews:
    def __init__(self):
        self.lock = threading.RLock()
        self.items = {}

    def _expire(self):
        now = time.monotonic()
        for key, value in list(self.items.items()):
            if now - value["created"] > REVIEW_SECONDS: del self.items[key]

    def stage(self, prepared):
        with self.lock:
            self._expire()
            if len(self.items) >= MAX_REVIEWS:
                del self.items[min(self.items, key=lambda key: self.items[key]["created"])]
            identity = uuid.uuid4().hex
            self.items[identity] = {**deepcopy(prepared), "created": time.monotonic(),
                                   "expires_at": (datetime.now(timezone.utc) + timedelta(seconds=REVIEW_SECONDS)).isoformat()}
            return self._public(identity, self.items[identity])

    def _get(self, identity):
        self._expire()
        if not re.fullmatch(r"[a-f0-9]{32}", identity) or identity not in self.items:
            raise TransferReviewStale("Pipeline file review expired, was discarded or was already saved; preview the file again")
        return self.items[identity]

    def _public(self, identity, item):
        definition = item["definition"]
        return {"review_id": identity, **{key: item[key] for key in ("expires_at", "source_version", "source_format", "checksum", "fingerprint")},
                "definition": definition.model_dump(by_alias=True), "roles": _summary(definition),
                "note": "Review these rules and explicitly choose the new pipeline's name and destination. Saving creates a new ID at v1; file approvals and record-specific choices are reset. Match source files, validate and compare before importing documents."}

    def discard(self, identity):
        with self.lock: self.items.pop(identity, None)

    def bundle(self, identity):
        with self.lock:
            item = self._get(identity)
            definition = item["definition"].model_dump(by_alias=True)
            return {"format": "docify.pipeline", "format_version": 1, "exported_from": {"pipeline_version": item["source_version"]},
                    "definition": definition, "sha256": _digest(definition)}

    def confirm(self, identity, request):
        with self.lock:
            item = self._get(identity)
            if not request.confirm_rules: raise ValueError("Review the pipeline rules and destination, then explicitly confirm saving a new pipeline")
            if not hmac.compare_digest(request.fingerprint, item["fingerprint"]):
                raise TransferReviewStale("The pipeline file review does not match this request; preview the file again")
            name = request.name.strip()
            if not name: raise ValueError("Enter a name for the new pipeline")
            definition = item["definition"].model_copy(deep=True)
            pipeline = save_definition(name, request.destination, definition.plan, definition.roles)
            del self.items[identity]  # One successful confirmation; failed saves remain retryable.
            return pipeline
