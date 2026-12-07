from __future__ import annotations

import json
import hashlib
import logging
import os
import threading
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, File, Form, HTTPException, Path as ApiPath, Query, Request, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.responses import JSONResponse
from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import __version__
from .config import load_configuration
from .engine import build_preview, dumps, extended, mongo_document
from .inference import infer_schema, profile_dataset, suggest_mappings
from .models import ImportRequest, MergePlan, ReviewPlan, TargetSchema
from .merge import build_merge_preview
from .mongo import import_preview
from .mongo import import_comparison
from .comparison import ComparisonStale, REVIEW_SECONDS, compare_preview
from .pipeline_models import ApplyPipelineRequest, CompareRequest, Destination, SavePipelineRequest, RestorePipelineRequest, ImportPipelineFileRequest
from .pipeline_transfer import MAX_FILE_BYTES, TransferReviewStale, TransferReviews, bundle_bytes, export_bundle, read_pipeline_file
from .pipeline_store import PipelineStoreError, compare_versions, get_pipeline_version, list_versions, restore_version
from .pipelines import PipelineConflict, bind_pipeline, get_pipeline, list_pipelines, match_roles, save_pipeline
from .parsers import MAX_BYTES, ParseError, parse_file
from . import history
from .preflight import attach_preflight
from .unique_check import attach_unique_check
from .preview_browser import browse_preview
from . import workspace_progress
from .design_advice import DesignAdviceRequest, advise
from .mongo_clients import client_for, close_clients
from . import physical_layouts

load_configuration()

@asynccontextmanager
async def application_lifespan(app):
    try:
        yield
    finally:
        close_clients()


app = FastAPI(title="Docify", version=__version__, description="Reviewable ingestion into MongoDB", docs_url=None, redoc_url=None, lifespan=application_lifespan)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])
STATIC = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=STATIC), name="static")
SESSIONS = {}
LOCK = threading.RLock()
TTL = 3600
MAX_SESSIONS = 5
MAX_TOTAL_BYTES = 25 * 1024 * 1024
LOGGER = logging.getLogger("uvicorn.error")
PIPELINE_TRANSFERS = TransferReviews()


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, error: RequestValidationError):
    if request.url.path == "/api/design-advice":
        # Do not echo invalid non-finite input values into a JSON error response.
        # The normal handler cannot serialize NaN/Infinity, turning a bad cost
        # into a server error instead of a useful validation response.
        return JSONResponse(status_code=422, content={"detail": [
            {"field": ".".join(map(str, item["loc"]))[:200], "message": item["msg"][:500]}
            for item in error.errors()[:25]]})
    return await request_validation_exception_handler(request, error)


def mongo_failure_message(error, stage: str) -> str:
    """Explain driver failures without returning raw messages or credentials."""
    from pymongo.errors import ConfigurationError, ConnectionFailure

    code = getattr(error, "code", None)
    # Inspect known markers locally; never return or log the exception text.
    markers = str(error).lower()
    if code == 18 or code == 8000 and any(t in markers for t in ("bad auth", "authentication failed")):
        advice = "Authentication failed. Check the Atlas database user's username and password, password URL encoding, and authSource."
    elif code == 13 or code == 8000 and any(t in markers for t in ("not authorized", "not allowed to do action", "unauthorized")):
        advice = "Permission denied. Check that the database user can list collections, create the collection and its validator, create indexes, and write to the configured database."
    elif code == 11000:
        advice = "A unique index conflicts with existing data. Inspect duplicate or missing record keys and other unique indexes in the destination collection."
    elif code in {85, 86}:
        advice = "The required unique index conflicts with an existing index. Inspect the destination collection's index definitions."
    elif code == 121:
        advice = "The destination collection's validator rejected a document. Compare its validator with the reviewed schema."
    elif isinstance(error, (ConfigurationError, ConnectionFailure)):
        if "certificate_verify_failed" in markers or "certificate verify failed" in markers:
            advice = "TLS certificate verification failed. Check the Python installation's CA certificates and any network TLS inspection."
        elif any(marker in markers for marker in ("ssl", "tls", "handshake")):
            advice = "A TLS connection failed. Check Atlas IP access, the Python/OpenSSL installation, and any VPN or firewall."
        elif any(marker in markers for marker in ("dns", "nxdomain", "resolution", "resolve", "_mongodb._tcp", "getaddrinfo", "nodename nor servname", "name or service not known")):
            advice = "DNS lookup failed. Check the Atlas connection hostname, cluster availability, and DNS access from this computer."
        elif isinstance(error, ConfigurationError):
            advice = "The connection settings are invalid. Check the complete Atlas URI, placeholders, password URL encoding, and driver options."
        else:
            advice = "The server could not be reached or the connection was interrupted. Check Atlas Network Access for this computer's current public IP, cluster availability, and any VPN or firewall."
    else:
        advice = "MongoDB rejected the operation. Check the database user's permissions, the destination validator, and its indexes."
    reference = type(error).__name__
    if isinstance(code, int):
        reference += f", code {code}"
    outcome = ("No document writes were attempted by this request." if stage in {"connection", "comparison"}
               else "Some records may have been written; inspect the collection before retrying.")
    return f"MongoDB {stage} failed ({reference}). {advice} {outcome}"


@app.middleware("http")
async def local_origin_only(request: Request, call_next):
    # Local developer tool: block cross-origin browser writes; never enable permissive CORS.
    origin = request.headers.get("origin")
    length = request.headers.get("content-length", "0")
    if length.isdecimal() and int(length) > MAX_TOTAL_BYTES + 2 * 1024 * 1024:
        return Response("Request body is too large", status_code=413)
    if request.method != "GET" and origin and origin.rstrip("/") != str(request.base_url).rstrip("/"):
        return Response("Cross-origin writes are disabled", status_code=403)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "no-store"
    response.headers["Content-Security-Policy"] = "default-src 'self'; style-src 'self'; script-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
    return response


def session_for(session_id):
    with LOCK:
        session = SESSIONS.get(session_id)
        if not session or time.monotonic() - session["created"] > TTL:
            SESSIONS.pop(session_id, None)
            raise HTTPException(404, "Session expired or was not found; upload the files again")
        return session


def analyze(files: list[tuple[str, bytes]], target: TargetSchema | None = None, *, matcher=None):
    if not 1 <= len(files) <= 10:
        raise ValueError("Choose between 1 and 10 files")
    if sum(len(content) for _, content in files) > MAX_TOTAL_BYTES:
        raise ValueError("Uploads total more than 25 MiB")
    datasets = [parse_file(name, content, f"source_{i}") for i, (name, content) in enumerate(files, 1)]
    if sum(len(dataset.records) for dataset in datasets) > 25_000:
        raise ValueError("At most 25,000 records per session are supported")
    profiles = [profile_dataset(dataset) for dataset in datasets]
    target = target or infer_schema(profiles)
    matching = {"method": "rules", "review_required": True}
    if matcher is not None:
        from .application_matching import enhanced_suggestions
        suggestions, matching = enhanced_suggestions(datasets, target, matcher["reference"], matcher["model"])
        matching["reference_sha256"] = matcher["reference_sha256"]
    else:
        suggestions = suggest_mappings(profiles, target)
    session_id = uuid.uuid4().hex
    with LOCK:
        for key, value in list(SESSIONS.items()):
            if time.monotonic() - value["created"] > TTL:
                del SESSIONS[key]
        if len(SESSIONS) >= MAX_SESSIONS:
            raise HTTPException(429, "Five review sessions are already open; discard one or restart the server")
        SESSIONS[session_id] = {"created": time.monotonic(), "datasets": datasets, "previews": {}, "comparisons": {},
                                "pipeline_context": None, "importing": False, "matcher": matcher, "matching": matching}
    merge_sources = []
    for profile in profiles:
        source_schema = infer_schema([profile])
        if not source_schema.record_key:
            candidate = next((f for f in source_schema.fields if (f.name == "id" or f.name.endswith("_id"))
                              and f.type in {"string", "integer"}), None)
            if candidate:
                candidate.required, candidate.nullable = True, False
                source_schema.record_key = candidate.name
        merge_sources.append({"dataset_id": profile["id"], "schema": source_schema.model_dump(),
                              "mappings": suggest_mappings([profile], source_schema)})
    return {"session_id": session_id, "datasets": profiles, "schema": target.model_dump(), "mappings": suggestions,
            "merge_sources": merge_sources, "matching": matching}


@app.get("/")
def home():
    return FileResponse(STATIC / "index.html")


@app.get("/docs", include_in_schema=False)
def api_reference():
    return FileResponse(STATIC / "docs.html")


@app.get("/api/health")
def health():
    return {"status": "ok", "mongodb_configured": bool(os.getenv("MONGODB_URI", "").strip()), "version": __version__,
            "destination": {"database": os.getenv("DOCIFY_DATABASE", "docify_demo"), "collection": os.getenv("DOCIFY_COLLECTION", "students")},
            "enhanced_matching_configured": bool(os.getenv("DOCIFY_MATCHING_MODEL", "").strip()),
            "limits": {"file_mib": 10, "session_mib": 25, "records": 25_000, "session_minutes": 60,
                       "checked_writes": 25_000, "write_batch": 500}}


@app.get("/api/connection")
def connection_status():
    """Explicit read-only reachability test; ping does not prove write access."""
    from datetime import datetime, timezone
    from pymongo import MongoClient
    from pymongo.errors import PyMongoError
    uri = os.getenv("MONGODB_URI", "").strip()
    result = {"configured": bool(uri), "connected": False,
              "checked_at": datetime.now(timezone.utc).isoformat(),
              "message": "MongoDB is not configured. Previews and exports remain available."}
    if uri:
        try:
            with client_for(uri) as client:
                client.admin.command("ping")
            result.update(connected=True, message="MongoDB server is reachable. Destination permissions and rules are checked during comparison and import.")
        except (PyMongoError, ValueError) as error:
            result["message"] = mongo_failure_message(error, "connection")
    return result


@app.get("/api/sessions/{session_id}/progress")
def session_progress(session_id: str):
    return workspace_progress.public(session_for(session_id), LOCK)


@app.post("/api/design-advice")
def design_advice(request: DesignAdviceRequest):
    return advise(request)


@app.post("/api/analyze")
async def upload(files: list[UploadFile] = File(...), target_schema: str | None = Form(None),
                 matching_method: Literal["rules", "enhanced"] = Form("rules"),
                 reference: UploadFile | None = File(None)):
    blobs = []
    try:
        if not 1 <= len(files) <= 10:
            raise ValueError("Choose between 1 and 10 files")
        for file in files:
            content = await file.read(MAX_BYTES + 1)
            if len(content) > MAX_BYTES:
                raise ValueError("Each file must be 10 MiB or smaller")
            blobs.append((file.filename or "upload", content))
        if target_schema and len(target_schema.encode()) > 2 * 1024 * 1024:
            raise ValueError("Target schema exceeds 2 MiB")
        target = TargetSchema.model_validate_json(target_schema) if target_schema else None
        matcher = None
        if matching_method == "enhanced":
            if target is None or reference is None:
                raise ValueError("Enhanced matching needs a target schema and a separate file of target reference examples")
            raw = await reference.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES or sum(len(content) for _, content in blobs) + len(raw) > MAX_TOTAL_BYTES:
                raise ValueError("Reference and source uploads must fit the 10 MiB file and 25 MiB session limits")
            from .application_matching import configured_model
            matcher = {"model": configured_model(), "reference": parse_file(reference.filename or "reference.csv", raw, "reference"),
                       "reference_sha256": hashlib.sha256(raw).hexdigest()}
        elif reference is not None:
            raise ValueError("Choose enhanced matching to use a target reference file")
        return analyze(blobs, target, matcher=matcher)
    except (ValueError, ParseError, ValidationError) as error:
        raise HTTPException(400, str(error)) from error
    finally:
        for file in files:
            await file.close()
        if reference is not None:
            await reference.close()


def require_development_examples():
    if os.getenv("DOCIFY_ENABLE_DEMOS") != "1":
        raise HTTPException(404, "Example endpoints are disabled in the application")


@app.post("/api/demo", include_in_schema=False)
def demo():
    require_development_examples()
    # Bundled data lives in the package, so the demo also works after pip installation.
    root = STATIC / "demo"
    files = [(name, (root / name).read_bytes()) for name in ["students.csv", "enrollment.json", "updates.xlsx"]]
    target = TargetSchema.model_validate_json((root / "schema.json").read_text())
    return analyze(files, target)


@app.post("/api/merge-demo", include_in_schema=False)
def merge_demo():
    require_development_examples()
    root = STATIC / "merge_demo"
    return analyze([(name, (root / name).read_bytes()) for name in ["students.csv", "addresses.json", "enrollments.xlsx"]])


@app.post("/api/pipeline-demo", include_in_schema=False)
def pipeline_demo():
    require_development_examples()
    root = STATIC / "pipeline_demo"
    # Deliberately different names and order from the v0.2 merge demo.
    names = ["course_enrollments_october.xlsx", "students_october.csv", "home_addresses_october.json"]
    return analyze([(name, (root / name).read_bytes()) for name in names])


@app.post("/api/preview-browser-demo", include_in_schema=False)
def preview_browser_demo():
    require_development_examples()
    root = STATIC / "review_demo"
    schema = TargetSchema.model_validate_json((root / "schema.json").read_text())
    return analyze([(name, (root / name).read_bytes()) for name in ("students.csv", "other.csv")], schema)


@app.get("/api/pipelines")
def pipelines_list():
    try:
        return {"pipelines": list_pipelines()}
    except PipelineStoreError as error:
        raise HTTPException(503, str(error)) from error
    except (OSError, ValueError) as error:
        raise HTTPException(500, "Saved pipelines could not be read; check the configured state directory") from error


@app.get("/api/pipelines/{pipeline_id}")
def pipeline_get(pipeline_id: str):
    try:
        return get_pipeline(pipeline_id).model_dump(by_alias=True)
    except PipelineStoreError as error:
        raise HTTPException(503, str(error)) from error
    except FileNotFoundError as error:
        raise HTTPException(404, str(error)) from error
    except ValueError as error:
        raise HTTPException(400, "Invalid saved pipeline") from error


def pipeline_version_call(callback):
    try: return callback()
    except PipelineStoreError as error: raise HTTPException(503, str(error)) from error
    except PipelineConflict as error: raise HTTPException(409, str(error)) from error
    except FileNotFoundError as error: raise HTTPException(404, str(error)) from error
    except ValueError as error: raise HTTPException(400, str(error)) from error


@app.get("/api/pipelines/{pipeline_id}/versions")
def pipeline_versions(pipeline_id: str, limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0, le=1_000_000)):
    return pipeline_version_call(lambda: list_versions(pipeline_id, limit, offset))


@app.get("/api/pipelines/{pipeline_id}/versions/{version}")
def pipeline_version(pipeline_id: str, version: int = ApiPath(ge=1)):
    return pipeline_version_call(lambda: get_pipeline_version(pipeline_id, version).model_dump(by_alias=True))


@app.get("/api/pipelines/{pipeline_id}/versions/{version}/export")
def pipeline_version_export(pipeline_id: str, version: int = ApiPath(ge=1)):
    pipeline = pipeline_version_call(lambda: get_pipeline_version(pipeline_id, version))
    return Response(pipeline.model_dump_json(by_alias=True, indent=2), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="docify-pipeline-{pipeline.id}-v{version}.json"'})


@app.get("/api/pipelines/{pipeline_id}/versions/{version}/bundle")
def pipeline_bundle_export(pipeline_id: str, version: int = ApiPath(ge=1)):
    bundle = pipeline_version_call(lambda: export_bundle(get_pipeline_version(pipeline_id, version)))
    return Response(pipeline_version_call(lambda: bundle_bytes(bundle)), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="docify-pipeline-{pipeline_id}-v{version}.bundle.json"'})


def pipeline_transfer_call(callback):
    try: return callback()
    except TransferReviewStale as error: raise HTTPException(409, str(error)) from error
    except PipelineStoreError as error: raise HTTPException(503, str(error)) from error
    except ValueError as error: raise HTTPException(400, str(error)) from error


@app.post("/api/pipeline-imports/preview")
def pipeline_file_preview(file: UploadFile = File(...)):
    try: raw = file.file.read(MAX_FILE_BYTES + 1)
    except OSError as error: raise HTTPException(400, "The pipeline JSON file could not be read; choose it again") from error
    finally: file.file.close()
    return pipeline_transfer_call(lambda: PIPELINE_TRANSFERS.stage(read_pipeline_file(raw)))


@app.get("/api/pipeline-imports/{review_id}/export")
def pipeline_file_review_export(review_id: str):
    bundle = pipeline_transfer_call(lambda: PIPELINE_TRANSFERS.bundle(review_id))
    return Response(pipeline_transfer_call(lambda: bundle_bytes(bundle)), media_type="application/json",
                    headers={"Content-Disposition": 'attachment; filename="docify-reviewed-pipeline.bundle.json"'})


@app.delete("/api/pipeline-imports/{review_id}")
def pipeline_file_discard(review_id: str):
    PIPELINE_TRANSFERS.discard(review_id)
    return {"discarded": True}


@app.post("/api/pipeline-imports/{review_id}/confirm")
def pipeline_file_confirm(review_id: str, request: ImportPipelineFileRequest):
    pipeline = pipeline_transfer_call(lambda: PIPELINE_TRANSFERS.confirm(review_id, request))
    return {"pipeline": pipeline.model_dump(by_alias=True),
            "message": "Pipeline saved with a new identity at v1. Match files to its roles, review the rules, validate and compare before importing documents."}


@app.get("/api/pipelines/{pipeline_id}/diff")
def pipeline_version_diff(pipeline_id: str, from_version: int = Query(ge=1), to_version: int = Query(ge=1), download: bool = False):
    result = pipeline_version_call(lambda: compare_versions(pipeline_id, from_version, to_version))
    if download:
        return Response(dumps(result, indent=2), media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="docify-pipeline-diff-{pipeline_id}-v{from_version}-v{to_version}.json"'})
    return {**result, "changes": result["changes"][:100], "sample_limit": 100}


def session_uses_pipeline(session, pipeline_id):
    return (session.get("pipeline_context") or {}).get("id") == pipeline_id or any(
        (preview.get("pipeline_context") or {}).get("id") == pipeline_id for preview in session["previews"].values())


def pipeline_idle(pipeline_id):
    if pipeline_id and any(s["importing"] and session_uses_pipeline(s, pipeline_id) for s in SESSIONS.values()):
        raise HTTPException(409, "Wait for imports using this pipeline before changing its saved rules")


def invalidate_pipeline_reviews(pipeline_id):
    # Call with LOCK held. Other sessions keep their old context and must reload.
    for session in SESSIONS.values():
        session["comparisons"] = {key: value for key, value in session["comparisons"].items()
                                  if (value["report"].get("pipeline_context") or {}).get("id") != pipeline_id}
        for result in session["previews"].values():
            if (result.get("pipeline_context") or {}).get("id") == pipeline_id:
                for key in ("database_review", "destination_validation", "unique_validation"): result.pop(key, None)


@app.post("/api/pipelines/{pipeline_id}/versions/{version}/restore")
def pipeline_version_restore(pipeline_id: str, request: RestorePipelineRequest, version: int = ApiPath(ge=1)):
    def restore():
        with LOCK:
            pipeline_idle(pipeline_id)
            pipeline = restore_version(pipeline_id, version, request.expected_version, request.confirm_restore)
            invalidate_pipeline_reviews(pipeline_id)
        return {"pipeline": pipeline.model_dump(by_alias=True), "restored_from": version,
                "message": "Rules and destination restored as a new version. Match files, review and validate the workflow, then compare again before importing. MongoDB documents were not changed."}
    return pipeline_version_call(restore)


@app.post("/api/sessions/{session_id}/pipelines")
def pipeline_save(session_id: str, request: SavePipelineRequest):
    session = session_for(session_id)
    result = preview_for(session_id, request.preview_id)
    try:
        with LOCK:
            if session["importing"]:
                raise HTTPException(409, "Wait for the import before saving its workflow")
            pipeline_idle(request.pipeline_id)
            pipeline = save_pipeline(result, session["datasets"], request.name, request.destination.model_dump(),
                                     request.pipeline_id, request.expected_version)
            context = {"id": pipeline.id, "name": pipeline.name, "version": pipeline.version}
            session["pipeline_context"] = context
            result["pipeline_context"] = context
            session["comparisons"] = {}
            result.pop("database_review", None)
            result.pop("destination_validation",None)
            result.pop("unique_validation",None)
            invalidate_pipeline_reviews(pipeline.id)
        return pipeline.model_dump(by_alias=True)
    except PipelineConflict as error:
        raise HTTPException(409, str(error)) from error
    except PipelineStoreError as error:
        raise HTTPException(503, str(error)) from error
    except FileNotFoundError as error:
        raise HTTPException(404, str(error)) from error
    except ValueError as error:
        raise HTTPException(400, str(error)) from error
    except OSError as error:
        raise HTTPException(500, "Pipeline could not be saved; check state-directory permissions") from error


@app.get("/api/sessions/{session_id}/pipeline-match/{pipeline_id}")
def pipeline_match(session_id: str, pipeline_id: str):
    session = session_for(session_id)
    pipeline_data = pipeline_get(pipeline_id)
    from .pipeline_models import Pipeline
    pipeline = Pipeline.model_validate(pipeline_data)
    return {"pipeline": pipeline_data, "matches": match_roles(pipeline, session["datasets"])}


@app.post("/api/sessions/{session_id}/pipeline-inspect/{pipeline_id}")
def pipeline_inspect(session_id: str, pipeline_id: str, request: ApplyPipelineRequest):
    return _bind_pipeline(session_id, pipeline_id, request, apply=False)


@app.post("/api/sessions/{session_id}/pipeline-apply/{pipeline_id}")
def pipeline_apply(session_id: str, pipeline_id: str, request: ApplyPipelineRequest):
    return _bind_pipeline(session_id, pipeline_id, request, apply=True)


def _bind_pipeline(session_id, pipeline_id, request, *, apply):
    session = session_for(session_id)
    try:
        pipeline = get_pipeline(pipeline_id)
        result = bind_pipeline(pipeline, session["datasets"], request, require_ack=apply)
        if apply:
            with LOCK:
                if session["importing"]:
                    raise HTTPException(409, "Wait for the import before applying another pipeline")
                session["previews"] = {}
                session["comparisons"] = {}
                session["pipeline_context"] = result["pipeline"]
                session["matching"] = {"method": "saved-pipeline", "pipeline": result["pipeline"]}
        return result
    except PipelineConflict as error:
        raise HTTPException(409, str(error)) from error
    except PipelineStoreError as error:
        raise HTTPException(503, str(error)) from error
    except FileNotFoundError as error:
        raise HTTPException(404, str(error)) from error
    except ValueError as error:
        raise HTTPException(400, str(error)) from error


@app.delete("/api/sessions/{session_id}")
def discard(session_id: str):
    with LOCK:
        session = SESSIONS.get(session_id)
        if session and session["importing"]:
            raise HTTPException(409, "An import is in progress")
        SESSIONS.pop(session_id, None)
    return {"discarded": True}


@app.post("/api/sessions/{session_id}/suggest")
def resuggest(session_id: str, schema: TargetSchema):
    session = session_for(session_id)
    if session.get("matcher") is not None:
        from .application_matching import enhanced_suggestions
        try:
            matcher = session["matcher"]
            mappings, matching = enhanced_suggestions(session["datasets"], schema, matcher["reference"], matcher["model"])
            matching["reference_sha256"] = matcher["reference_sha256"]
            session["matching"] = matching
            return {"mappings": mappings, "matching": matching}
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
    return {"mappings": suggest_mappings([profile_dataset(dataset) for dataset in session["datasets"]], schema)}


@app.post("/api/sessions/{session_id}/merge-suggest/{dataset_id}")
def merge_suggest(session_id: str, dataset_id: str, schema: TargetSchema):
    session = session_for(session_id)
    dataset = next((d for d in session["datasets"] if d.id == dataset_id), None)
    if dataset is None:
        raise HTTPException(404, "Dataset was not found")
    return {"mappings": suggest_mappings([profile_dataset(dataset)], schema)}


def store_preview(session, result):
    preview_id = uuid.uuid4().hex
    with LOCK:
        if session["importing"]:
            raise HTTPException(409, "Wait for the current import before changing its preview")
        session["previews"] = {preview_id: result}
        session["comparisons"] = {}
        result["matching"] = dict(session.get("matching", {"method": "rules"}))
        if result.get("mode") == "merge" and not session.get("pipeline_context"):
            result["matching"] = {"method": "rules-and-reviewed-relationships"}
        if session.get("pipeline_context"):
            result["pipeline_context"] = dict(session["pipeline_context"])
    return preview_payload(preview_id, result)


def preview_payload(preview_id, result):
    payload = {"preview_id": preview_id, "summary": result["summary"], "schema": result["schema"],
               "accepted": result["accepted"][:100], "rejected": result["rejected"][:100],
               "duplicates": result["duplicates"][:100], "validator": result["validator"], "sample_limit": 100,
               "mode": result.get("mode", "flat"), "unmatched": result.get("unmatched", [])[:100],
               "matching": result.get("matching"), "layout": result.get("layout"), "layout_report": result.get("layout_report"), "timings_seconds": result.get("timings_seconds"),
               "identity_conflicts": sum(any(i.get("code") == "duplicate_conflict" for i in row.get("errors", [])) for row in physical_layouts.canonical(result)["rejected"]),
               "identity_review": result.get("identity_review"), "source_schema": result.get("layout_source", result)["schema"]}
    # Unresolved conflicts take priority so large sessions can be reviewed in batches.
    payload["conflicts"] = sorted(result.get("conflicts", []), key=lambda c: c["resolved"])[:100]
    return json.loads(dumps(payload))


@app.post("/api/sessions/{session_id}/select-layout")
def select_layout(session_id: str, request: physical_layouts.SelectionRequest):
    session = session_for(session_id)
    result = preview_for(session_id, request.preview_id)
    uri = os.getenv("MONGODB_URI", "").strip()
    if not uri:
        raise HTTPException(400, "Configure MongoDB before measuring layouts")
    with LOCK:
        try:
            notify = workspace_progress.start(session, "layout-selection", LOCK)
        except ValueError as error:
            raise HTTPException(409, str(error)) from error
        session["importing"] = True
        session["comparisons"] = {}
        for name in ("database_review", "destination_validation", "unique_validation"):
            result.pop(name, None)
    status = "failed"
    connected = False
    try:
        with client_for(uri) as client:
            client.admin.command("ping")
            database = client[request.destination.database]
            connected = True
            from .identity_review import prepare_identity
            notify("Checking record identity against the complete upload")
            source, identity = prepare_identity(session["datasets"], physical_layouts.canonical(result), request.group_fields)
            report = physical_layouts.measure(source, request, database, notify)
            report["identity_review"] = identity
            report["source_records"] = source["summary"]["total"]
            report["rejected_records"] = len(source["rejected"])
            report["exact_duplicates"] = len(source["duplicates"])
            destination = request.destination.model_dump()
            known = physical_layouts.catalog_read(uri, destination)
            occupied = database[request.destination.collection].find_one({}, {"_id": 1}) is not None
            compatible = not occupied or known and known["layout"] == report["selected"]["layout"] and all(known.get(k) == report["selected"].get(k) for k in ("group_fields", "source_key", "key_fields"))
            if occupied and not known and not identity["changed"] and report["selected"]["layout"] == "flat":
                compatible = True
            report["applied_to_preview"] = bool(compatible)
            if not compatible:
                report["note"] = "The fastest measured design differs from this existing collection. Choose a new collection to use it; no existing documents were reorganized."
                report["sha256"] = hashlib.sha256(dumps({k: v for k, v in report.items() if k != "sha256"}, sort_keys=True).encode()).hexdigest()
                session["layout_report"] = report
                status = "completed"
                prepared = source if identity["changed"] else None
                if prepared is not None:
                    prepared["layout_report"] = report
            else:
                report["sha256"] = hashlib.sha256(dumps({k: v for k, v in report.items() if k != "sha256"}, sort_keys=True).encode()).hexdigest()
                prepared = physical_layouts.materialize(source, report["selected"])
                prepared["layout_destination"] = destination
                prepared["layout_report"] = report
            if identity["changed"]:
                session.pop("pipeline_context", None)
        status = "completed"
    except (ValueError, TypeError) as error:
        raise HTTPException(400, str(error) if connected else "Check the MongoDB connection settings before measuring layouts") from error
    except OSError as error:
        raise HTTPException(503, "Local layout settings are unavailable; check the state directory") from error
    except Exception as error:
        from pymongo.errors import PyMongoError
        if isinstance(error, PyMongoError):
            raise HTTPException(503, mongo_failure_message(error, "comparison")) from error
        raise
    finally:
        with LOCK:
            session["importing"] = False
            workspace_progress.finish(session, status, LOCK)
    session["layout_report"] = report
    return {"report": report, "preview": store_preview(session, prepared) if prepared is not None else None}


@app.get("/api/sessions/{session_id}/layout-report")
def layout_report(session_id: str):
    report = session_for(session_id).get("layout_report")
    if report is None:
        raise HTTPException(404, "Measure layouts before downloading a report")
    return Response(dumps(report, indent=2), media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="docify-layout-measurement.json"'})


@app.post("/api/sessions/{session_id}/preview")
def preview(session_id: str, plan: ReviewPlan):
    started = time.perf_counter()
    session = session_for(session_id)
    if session.get("matcher") is not None and any(not mapping.confirmed for mapping in plan.mappings):
        raise HTTPException(400, "Confirm every enhanced mapping or explicit skip before validating")
    session = session_for(session_id)
    try:
        result = build_preview(session["datasets"], plan)
        result["review_plan"] = plan.model_dump(by_alias=True)
        result["timings_seconds"] = {"validation_seconds": time.perf_counter() - started}
    except ValueError as error:
        raise HTTPException(400, str(error)) from error
    return store_preview(session, result)


@app.post("/api/sessions/{session_id}/merge-preview")
def merge_preview(session_id: str, plan: MergePlan):
    session = session_for(session_id)
    try:
        result = build_merge_preview(session["datasets"], plan)
    except (ValueError, TypeError, OverflowError) as error:
        raise HTTPException(400, str(error)) from error
    return store_preview(session, result)


def preview_for(session_id, preview_id):
    session = session_for(session_id)
    result = session["previews"].get(preview_id)
    if result is None:
        raise HTTPException(404, "Preview is stale or missing; validate again")
    return result


@app.get("/api/sessions/{session_id}/previews/{preview_id}/records")
def preview_records(session_id: str, preview_id: str, kind: Literal["accepted", "rejected", "duplicates", "unmatched"] = "accepted",
                    q: str = Query("", max_length=100), source_id: str = Query("", max_length=64),
                    error_field: str = Query("", max_length=256), error_code: str = Query("", max_length=64),
                    offset: int = Query(0, ge=0, le=100_000), limit: int = Query(25, ge=1, le=100), download: bool = False):
    result = preview_for(session_id, preview_id)
    try:
        data = browse_preview(result, kind=kind, query=q, source_id=source_id, error_field=error_field, error_code=error_code,
                              offset=offset, limit=limit, download=download)
    except ValueError as error:
        raise HTTPException(400, str(error)) from error
    data["preview_id"] = preview_id
    if download:
        return Response(dumps(data, indent=2), media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="docify-{kind}-filtered-{preview_id}.json"'})
    return json.loads(dumps(data))


@app.get("/api/sessions/{session_id}/export/{preview_id}/{kind}")
def export(session_id: str, preview_id: str, kind: str):
    result = preview_for(session_id, preview_id)
    if kind == "documents":
        data = [extended(mongo_document(entry)) for entry in result["accepted"]]
    elif kind in {"rejected", "duplicates", "schema", "validator", "unmatched", "conflicts", "merge_plan", "database_review", "destination_validation", "unique_validation", "layout_report"}:
        if kind not in result:
            raise HTTPException(404, "This export is only available for a merge preview")
        data = result[kind]
    elif kind == "audit":
        data = result
    else:
        raise HTTPException(404, "Unknown export type")
    return Response(dumps(data, indent=2), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="docify-{kind}.json"'})


def prepare_layout_write(collection, preview, uri, destination):
    settings = preview.get("layout")
    if not settings:
        return
    known = physical_layouts.catalog_read(uri, destination)
    if known and any(known[k] != settings[k] for k in ("layout", "group_fields", "source_key", "key_fields")):
        raise ValueError("Destination layout changed; compare again before importing")
    physical_layouts.add_indexes(collection, preview)
    physical_layouts.catalog_write(uri, destination, settings)


@app.post("/api/sessions/{session_id}/compare")
def database_compare(session_id: str, request: CompareRequest):
    request_started = time.perf_counter()
    timings = {}
    session = session_for(session_id)
    result = preview_for(session_id, request.preview_id)
    uri = os.getenv("MONGODB_URI", "").strip()
    if not uri:
        raise HTTPException(409, "Configure MONGODB_URI before comparing the database; previews and exports work offline")
    from pymongo import ReadPreference
    from pymongo.errors import PyMongoError
    stage = "connection"
    update_progress = None
    progress_status = "failed"
    try:
        with LOCK:
            if session["importing"]:
                raise HTTPException(409, "Wait for the current import before comparing again")
            try:
                update_progress = workspace_progress.start(session, "comparison", LOCK)
            except ValueError as error:
                raise HTTPException(409, str(error)) from error
            session["comparisons"] = {}
            result.pop("database_review", None)
            result.pop("destination_validation",None)
            result.pop("unique_validation",None)
        context = result.get("pipeline_context")
        if context and get_pipeline(context["id"]).version != context["version"]:
            raise PipelineConflict("Saved pipeline changed; reload it before reviewing database changes")
        started = time.perf_counter()
        with client_for(uri) as client:
            client.admin.command("ping")
            timings["connection_seconds"] = time.perf_counter() - started
            stage = "comparison"
            collection=client[request.destination.database][request.destination.collection].with_options(read_preference=ReadPreference.PRIMARY)
            destination = request.destination.model_dump()
            if result.get("layout_destination") and result["layout_destination"] != destination:
                raise ValueError("The measured layout belongs to another destination; measure again or revalidate")
            prepared = physical_layouts.prepare_destination(result, collection, uri, destination)
            if prepared is not result:
                result.clear(); result.update(prepared)
            update_progress("Comparing destination documents")
            started = time.perf_counter()
            review = compare_preview(result,collection)
            timings["comparison_seconds"] = time.perf_counter() - started
            update_progress("Checking destination rules")
            started = time.perf_counter()
            attach_preflight(result,collection,review)
            timings["destination_check_seconds"] = time.perf_counter() - started
            update_progress("Checking unique values across the complete batch")
            started = time.perf_counter()
            attach_unique_check(result,collection,review,mode="batched",max_writes=25_000)
            timings["unique_check_seconds"] = time.perf_counter() - started
        timings["total_seconds"] = time.perf_counter() - request_started
        review["report"]["timings_seconds"] = timings
        comparison_id = uuid.uuid4().hex
        from datetime import datetime, timezone, timedelta
        report = {**review["report"], "comparison_id": comparison_id, "preview_id": request.preview_id,
                  "destination": request.destination.model_dump(), "pipeline_context": context,
                  "plan_hash": hashlib.sha256(dumps(result.get("merge_plan", result["schema"]), sort_keys=True).encode()).hexdigest(),
                  "expires_at": (datetime.now(timezone.utc) + timedelta(seconds=REVIEW_SECONDS)).isoformat()}
        review.update(preview_id=request.preview_id, destination=request.destination.model_dump(), report=report)
        with LOCK:
            if session["previews"].get(request.preview_id) is not result or session["importing"] or result.get("pipeline_context") != context:
                raise HTTPException(409, "Preview changed during comparison; validate and compare again")
            session["comparisons"] = {comparison_id: review}
            result["database_review"] = report
            result["destination_validation"]=report["destination_validation"]
            result["unique_validation"]=report["unique_validation"]
        validation=report["destination_validation"]
        unique=report["unique_validation"]
        progress_status = "completed"
        return {**report, "physical_preview": preview_payload(request.preview_id, result) if result.get("layout") else None,
                "changes": report["changes"][:100], "unchanged": report["unchanged"][:100], "sample_limit": 100,
                "unique_validation":{**unique,"issues":unique["issues"][:100],"issue_count":len(unique["issues"]),"sample_limit":100},
                "destination_validation":{**validation,"issues":validation["issues"][:100],"issue_count":len(validation["issues"]),"sample_limit":100}}
    except (PipelineConflict, ComparisonStale) as error:
        raise HTTPException(409, str(error)) from error
    except PipelineStoreError as error:
        raise HTTPException(503, str(error)) from error
    except ValueError as error:
        message = "Invalid MongoDB connection settings; check the URI and driver options" if stage == "connection" else str(error)
        raise HTTPException(400, message) from error
    except FileNotFoundError as error:
        raise HTTPException(409, "Saved pipeline is unavailable; reload the workflow") from error
    except PyMongoError as error:
        message = mongo_failure_message(error, "comparison")
        LOGGER.warning("%s", message)
        raise HTTPException(503, message) from error
    finally:
        if update_progress is not None:
            workspace_progress.finish(session, progress_status, LOCK)


def record_import_outcome(run_id,report,status=None):
    if run_id is None:return False
    try:
        history.finish_run(run_id,report,status)
        return True
    except history.HistoryError:
        LOGGER.warning("Import outcome could not be saved to local history; inspect the returned result and MongoDB")
        return False


@app.get("/api/imports")
def import_history(limit: int=Query(50,ge=1,le=100),offset: int=Query(0,ge=0,le=1_000_000)):
    try:return history.list_runs(limit,offset)
    except history.HistoryError as error:raise HTTPException(503,str(error)) from error


def history_entry(run_id,*,include_failures=False):
    try:return history.get_run(run_id,include_failures=include_failures)
    except FileNotFoundError as error:raise HTTPException(404,str(error)) from error
    except ValueError as error:raise HTTPException(400,"Invalid import identifier") from error
    except history.HistoryError as error:raise HTTPException(503,str(error)) from error


@app.get("/api/imports/{run_id}")
def import_history_detail(run_id: str):
    return history_entry(run_id)


@app.get("/api/imports/{run_id}/failed")
def import_failed_export(run_id: str):
    entry=history_entry(run_id,include_failures=True)
    payload={"run_id":run_id,"status":entry["status"],"destination":entry["destination"],"pipeline":entry["pipeline"],
             "failed_count":len(entry["failed_records"]),"records":entry["failed_records"],
             "note":"Known rejected writes only. Correct the original sources and create a fresh preview/comparison before retrying. Concurrent conflicts and uncertain writes are not assigned guessed record outcomes."}
    return Response(dumps(payload,indent=2),media_type="application/json",
                    headers={"Content-Disposition":f'attachment; filename="docify-failed-{run_id}.json"'})


@app.post("/api/sessions/{session_id}/import")
def import_records(session_id: str, request: ImportRequest):
    request_started = time.perf_counter()
    timings = {}
    if not request.confirm_write:
        raise HTTPException(400, "Explicitly confirm the MongoDB write")
    uri = os.getenv("MONGODB_URI", "").strip()
    if not uri:
        raise HTTPException(409, "Set MONGODB_URI in your project .env or terminal, then restart Docify; preview and exports work without it")
    session = session_for(session_id)
    result = preview_for(session_id, request.preview_id)
    if result["summary"].get("unresolved_conflicts", 0):
        raise HTTPException(409, "Resolve or explicitly reject every conflict, then rebuild the merge preview before importing")
    review = None
    if request.comparison_id or result.get("mode") == "merge":
        review = session.get("comparisons", {}).get(request.comparison_id)
        context = result.get("pipeline_context")
        if review is None and context and pipeline_get(context["id"])["version"] != context["version"]:
            raise HTTPException(409,"Saved pipeline changed; reload its rules, validate and compare again before importing")
        if not request.confirm_changes or review is None or review["preview_id"] != request.preview_id:
            raise HTTPException(409, "Compare the current preview with MongoDB and approve its database changes before importing")
        if "preflight" not in review:
            raise HTTPException(409,"Destination validation review is missing; compare again before importing")
        if "unique_check" not in review:
            raise HTTPException(409,"Unique-index review is missing; compare again before importing")
    with LOCK:
        if session["importing"]:
            raise HTTPException(409, "An import for this session is already running")
        if review is not None and session["comparisons"].get(request.comparison_id) is not review:
            raise HTTPException(409, "Database review is stale; compare again")
        try:
            update_progress = workspace_progress.start(session, "import", LOCK)
        except ValueError as error:
            raise HTTPException(409, str(error)) from error
        session["importing"] = True
    from pymongo import ReadPreference
    from pymongo.errors import PyMongoError
    stage = "connection"
    run_id = None
    progress_status = "failed"
    try:
        context = review["report"].get("pipeline_context") if review else None
        destination = review["destination"] if review else {"database":os.getenv("DOCIFY_DATABASE","docify_demo"),
                                                          "collection":os.getenv("DOCIFY_COLLECTION","students")}
        started = time.perf_counter()
        run_id=history.start_run({"destination":destination,"pipeline":context,"preview_id":request.preview_id,
                                 "mode":result.get("mode","flat"),"record_key":result["schema"]["record_key"],
                                 "accepted":len(result["accepted"]),
                                 "matching":result.get("matching"),
                                 "layout":result.get("layout"),
                                 "destination_validation":({key:value for key,value in review["report"]["destination_validation"].items() if key!="issues"} if review else None),
                                 "unchecked_validation_confirmed":bool(review and review["report"]["destination_validation"]["requires_unchecked_confirmation"] and request.confirm_unchecked_validation),
                                 "unique_validation":({key:value for key,value in review["report"]["unique_validation"].items() if key!="issues"} if review else None),
                                 "unchecked_indexes_confirmed":bool(review and review["report"]["unique_validation"]["requires_unchecked_confirmation"] and request.confirm_unchecked_indexes),
                                 "plan_hash":hashlib.sha256(dumps(result.get("merge_plan",result["schema"]),sort_keys=True).encode()).hexdigest()})
        timings["journal_start_seconds"] = time.perf_counter() - started
        if context and get_pipeline(context["id"]).version != context["version"]:
            raise ComparisonStale("Saved pipeline changed since the review; reload it and compare again. No document writes were attempted.")
        started = time.perf_counter()
        with client_for(uri) as client:
            # Separate connection/authentication failures from a possibly partial import.
            client.admin.command("ping")
            timings["connection_seconds"] = time.perf_counter() - started
            stage = "import"
            if review is not None:
                collection=client[destination["database"]][destination["collection"]].with_options(read_preference=ReadPreference.PRIMARY)
                report=import_comparison(result,collection,review,request.batch_size,
                                         allow_unchecked_indexes=request.confirm_unchecked_indexes,
                                         allow_unchecked_validation=request.confirm_unchecked_validation,
                                         progress=update_progress, timings=timings,
                                         destination_ready=lambda c, p: prepare_layout_write(c, p, uri, destination))
            else:
                report=import_preview(result,client[destination["database"]][destination["collection"]],request.batch_size)
        report["timings_seconds"] = timings
        if result.get("layout"):
            report["layout"] = result["layout"]
            report["logical_records"] = result["summary"].get("logical_records", len(result["accepted"]))
            report["logical_changes"] = result["summary"].get("logical_changes")
        timings["total_seconds"] = time.perf_counter() - request_started
        saved=record_import_outcome(run_id,report)
        timings["total_seconds"] = time.perf_counter() - request_started
        progress_status = "completed" if report.get("complete") else "needs_attention"
        public=history.public_report(report)
        public["failed_total"]=len(public["failed"])
        public["failed"]=public["failed"][:100]
        public.update(run_id=run_id,history_saved=saved)
        if not saved:public["history_warning"]="The import result is available, but its final history entry could not be saved. Inspect MongoDB before retrying."
        return public
    except history.HistoryError as error:
        raise HTTPException(503,"Import history could not be started. No document writes were attempted. Check the local state directory and disk space.") from error
    except ComparisonStale as error:
        record_import_outcome(run_id,{"complete":False,"message":str(error)},"blocked")
        raise HTTPException(409, str(error)) from error
    except FileNotFoundError as error:
        record_import_outcome(run_id,{"complete":False,"message":"Saved pipeline is unavailable. No document writes were attempted."},"blocked")
        raise HTTPException(409, "Saved pipeline is unavailable; reload the workflow. No document writes were attempted.") from error
    except PipelineStoreError as error:
        message="Saved pipeline history is unavailable. No document writes were attempted; check the state directory and backups."
        record_import_outcome(run_id,{"complete":False,"message":message},"blocked")
        raise HTTPException(503, message) from error
    except ValueError as error:
        message = ("Invalid MongoDB connection settings; check the URI and database options. No document writes were attempted."
                   if stage == "connection" else "Invalid import settings; check the record key and batch size.")
        record_import_outcome(run_id,{"complete":False,"message":message,"counts_known":stage=="connection",
                                     "acknowledgement_uncertain":stage!="connection"},"failed" if stage=="connection" else "uncertain")
        raise HTTPException(400, message) from error
    except PyMongoError as error:
        message = mongo_failure_message(error, stage)
        LOGGER.warning("%s", message)
        record_import_outcome(run_id,{"complete":False,"message":message,"counts_known":stage=="connection",
                                     "acknowledgement_uncertain":stage!="connection"},"failed" if stage=="connection" else "uncertain")
        raise HTTPException(503, message) from error
    except Exception as error:
        message="An unexpected import error occurred. Inspect import history and compare with MongoDB before retrying."
        record_import_outcome(run_id,{"complete":False,"message":message,"counts_known":False,
                                     "acknowledgement_uncertain":stage!="connection"},"failed" if stage=="connection" else "uncertain")
        LOGGER.warning("Unexpected import error; raw exception details were omitted")
        raise HTTPException(500,message) from error
    finally:
        with LOCK:
            session["importing"] = False
            workspace_progress.finish(session, progress_status, LOCK)
            if review is not None:
                session["comparisons"] = {}
