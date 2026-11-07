"""Append-only pipeline snapshots; legacy JSON is read without rewriting it.

SQLite serializes version increments across processes. Migrating the retained
legacy head and appending its successor happen in the same transaction.
"""
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import uuid

from pydantic import ValidationError

from .pipeline_models import Pipeline

MAX_PIPELINES = 100
MAX_VERSIONS = 100
MAX_SNAPSHOT_BYTES = 2 * 1024 * 1024
IDENTIFIER = re.compile(r"[a-f0-9]{32}")


class PipelineConflict(ValueError):
    pass


class PipelineStoreError(Exception):
    pass


class PipelineNotFound(FileNotFoundError):
    pass


def state_directory():
    return Path(os.getenv("DOCIFY_STATE_DIR", str(Path.cwd() / "docify_state"))).expanduser().resolve() / "pipelines"


def _path(pipeline_id):
    if not IDENTIFIER.fullmatch(pipeline_id):
        raise ValueError("Invalid pipeline identifier")
    return state_directory() / (pipeline_id + ".json")


def _database_path():
    return state_directory().parent / "pipelines.sqlite3"


@contextmanager
def _connection(*, write=False):
    db = None
    try:
        path = _database_path()
        if not write and not path.exists():
            yield None
            return
        if write:
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            descriptor = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
            os.close(descriptor)
        db = sqlite3.connect(str(path) if write else path.as_uri() + "?mode=ro", uri=not write, timeout=5, isolation_level=None)
        db.row_factory = sqlite3.Row
        if write:
            db.execute("""CREATE TABLE IF NOT EXISTS pipeline_versions (
                pipeline_id TEXT NOT NULL, version INTEGER NOT NULL CHECK(version >= 1),
                name TEXT NOT NULL, destination TEXT NOT NULL, updated_at TEXT NOT NULL,
                operation TEXT NOT NULL CHECK(operation IN ('saved','restored','legacy')),
                restored_from INTEGER, document TEXT NOT NULL, sha256 TEXT NOT NULL,
                PRIMARY KEY(pipeline_id, version))""")
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        # A concurrent first writer may have created the SQLite file but not its
        # table yet. Treat an empty database as having no retained snapshots.
        ready = write or db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='pipeline_versions'").fetchone()
        if not ready and db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchone():
            raise PipelineStoreError("The pipeline history database has an unexpected schema; inspect backups before continuing")
        yield db if ready else None
        if write: db.commit()
        else: db.rollback()
    except PipelineNotFound:
        raise
    except (sqlite3.Error, OSError) as error:
        raise PipelineStoreError("Saved pipeline data could not be read or written; check state-directory permissions, disk space and backups") from error
    finally:
        if db is not None: db.close()  # Any uncommitted mutation is rolled back.


def _legacy(pipeline_id):
    path = _path(pipeline_id)
    try:
        if not path.is_file(): return None
        with path.open("rb") as stream: raw = stream.read(MAX_SNAPSHOT_BYTES + 1)
        if len(raw) > MAX_SNAPSHOT_BYTES:
            raise PipelineStoreError("The saved pipeline exceeds the 2 MiB snapshot limit")
        pipeline = Pipeline.model_validate_json(raw)
        if pipeline.id != pipeline_id:
            raise PipelineStoreError("The saved pipeline identity does not match its file")
        return pipeline
    except (OSError, ValidationError) as error:
        raise PipelineStoreError("A saved legacy pipeline could not be read; inspect its backup before continuing") from error


def _payload(pipeline):
    document = json.dumps(pipeline.model_dump(by_alias=True), ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    raw = document.encode("utf-8")
    if len(raw) > MAX_SNAPSHOT_BYTES:
        raise ValueError("Saved pipeline definitions must fit within 2 MiB")
    return document, hashlib.sha256(raw).hexdigest()


def _decode(row):
    if not isinstance(row["document"], str):
        raise PipelineStoreError("A saved pipeline snapshot has an invalid storage format")
    raw = row["document"].encode("utf-8")
    if len(raw) > MAX_SNAPSHOT_BYTES or hashlib.sha256(raw).hexdigest() != row["sha256"]:
        raise PipelineStoreError("A saved pipeline snapshot failed its integrity check; inspect backups before continuing")
    try: pipeline = Pipeline.model_validate_json(raw)
    except ValidationError as error:
        raise PipelineStoreError("A saved pipeline snapshot is invalid; inspect backups before continuing") from error
    if pipeline.id != row["pipeline_id"] or pipeline.version != row["version"]:
        raise PipelineStoreError("A saved pipeline snapshot has an inconsistent identity/version")
    return pipeline


def _head(db, pipeline_id):
    row = db.execute("SELECT * FROM pipeline_versions WHERE pipeline_id=? ORDER BY version DESC LIMIT 1", (pipeline_id,)).fetchone() if db else None
    return _decode(row) if row else _legacy(pipeline_id)


def _required(pipeline):
    if pipeline is None: raise PipelineNotFound("Saved pipeline was not found")
    return pipeline


def get_pipeline(pipeline_id):
    _path(pipeline_id)
    with _connection() as db: return _required(_head(db, pipeline_id))


def _ids(db):
    ids = {row[0] for row in db.execute("SELECT DISTINCT pipeline_id FROM pipeline_versions")} if db else set()
    root = state_directory()
    if root.is_dir():
        ids.update(path.stem for path in root.glob("*.json") if IDENTIFIER.fullmatch(path.stem))
    return ids


def list_pipelines():
    with _connection() as db:
        result = []
        for identity in sorted(_ids(db)):
            pipeline = _required(_head(db, identity))
            result.append({"id": pipeline.id, "name": pipeline.name, "version": pipeline.version,
                           "destination": pipeline.destination.model_dump(), "updated_at": pipeline.updated_at})
        return sorted(result, key=lambda p: (p["name"].casefold(), p["id"]))


def _insert(db, pipeline, operation, restored_from=None):
    document, digest = _payload(pipeline)
    db.execute("INSERT INTO pipeline_versions VALUES(?,?,?,?,?,?,?,?,?)",
               (pipeline.id, pipeline.version, pipeline.name, json.dumps(pipeline.destination.model_dump()),
                pipeline.updated_at, operation, restored_from, document, digest))


def _retain_legacy(db, previous):
    if previous is not None and not db.execute("SELECT 1 FROM pipeline_versions WHERE pipeline_id=?", (previous.id,)).fetchone():
        _insert(db, previous, "legacy")


def _next(db, previous, expected_version):
    if previous.version != expected_version:
        raise PipelineConflict("Pipeline changed since it was loaded; reload it before saving or restoring a version")
    count = db.execute("SELECT count(*) FROM pipeline_versions WHERE pipeline_id=?", (previous.id,)).fetchone()[0]
    if max(1, count) >= MAX_VERSIONS:
        raise ValueError("At most 100 retained versions per pipeline are supported; save a separate pipeline to continue")
    return previous.version + 1


def save_definition(name, destination, plan, roles, pipeline_id=None, expected_version=None):
    if pipeline_id: _path(pipeline_id)
    elif expected_version is not None: raise ValueError("expected_version requires an existing pipeline_id")
    with _connection(write=True) as db:
        previous = _required(_head(db, pipeline_id)) if pipeline_id else None
        if previous:
            version = _next(db, previous, expected_version)
        else:
            if len(_ids(db)) >= MAX_PIPELINES: raise ValueError("At most 100 saved pipelines are supported")
            pipeline_id, version = uuid.uuid4().hex, 1
        now = datetime.now(timezone.utc).isoformat()
        pipeline = Pipeline(id=pipeline_id, name=name, version=version, destination=destination, plan=plan, roles=roles,
                            created_at=previous.created_at if previous else now, updated_at=now)
        _retain_legacy(db, previous)
        _insert(db, pipeline, "saved")
    return pipeline


def _version(db, pipeline_id, version):
    if not isinstance(version, int) or isinstance(version, bool) or version < 1: raise ValueError("Invalid pipeline version")
    current = _required(_head(db, pipeline_id))
    row = db.execute("SELECT * FROM pipeline_versions WHERE pipeline_id=? AND version=?", (pipeline_id, version)).fetchone() if db else None
    if row: return _decode(row)
    if version == current.version: return current
    raise PipelineNotFound("This pipeline version was not retained; versions overwritten before V0.7 cannot be recovered")


def get_pipeline_version(pipeline_id, version):
    _path(pipeline_id)
    with _connection() as db: return _version(db, pipeline_id, version)


def list_versions(pipeline_id, limit=50, offset=0):
    _path(pipeline_id)
    if not 1 <= limit <= 100 or not 0 <= offset <= 1_000_000: raise ValueError("Invalid version-list pagination")
    with _connection() as db:
        current = _required(_head(db, pipeline_id))
        rows = db.execute("SELECT version,name,destination,updated_at,operation,restored_from,sha256 FROM pipeline_versions WHERE pipeline_id=? ORDER BY version DESC LIMIT ? OFFSET ?",
                          (pipeline_id, limit, offset)).fetchall() if db else []
        total, earliest = db.execute("SELECT count(*),min(version) FROM pipeline_versions WHERE pipeline_id=?", (pipeline_id,)).fetchone() if db else (0, None)
        if not total:
            _, digest = _payload(current)
            total, earliest = 1, current.version
            rows = [{"version": current.version, "name": current.name, "destination": json.dumps(current.destination.model_dump()),
                     "updated_at": current.updated_at, "operation": "legacy", "restored_from": None, "sha256": digest}] if offset == 0 else []
        versions = [{**{k: row[k] for k in ("version", "name", "updated_at", "operation", "restored_from", "sha256")},
                     "destination": json.loads(row["destination"]), "is_current": row["version"] == current.version} for row in rows]
        return {"pipeline_id": pipeline_id, "current_version": current.version, "earliest_version": earliest, "total": total,
                "versions": versions, "next_offset": offset + len(rows) if offset + len(rows) < total else None,
                "note": "Versions overwritten before V0.7 are unavailable. Restoring creates a new version and never changes MongoDB documents."}


def restore_version(pipeline_id, version, expected_version, confirm_restore=False):
    _path(pipeline_id)
    if not confirm_restore: raise ValueError("Explicitly confirm restoring these pipeline rules and destination as a new version")
    with _connection(write=True) as db:
        previous = _required(_head(db, pipeline_id))
        new_version = _next(db, previous, expected_version)
        if version == previous.version: raise ValueError("Choose an earlier retained pipeline version to restore")
        source = _version(db, pipeline_id, version)
        restored = Pipeline.model_validate({**source.model_dump(by_alias=True), "version": new_version,
                                            "created_at": previous.created_at, "updated_at": datetime.now(timezone.utc).isoformat()})
        _retain_legacy(db, previous)
        _insert(db, restored, "restored", version)
    return restored


def compare_versions(pipeline_id, from_version, to_version):
    _path(pipeline_id)
    with _connection() as db:
        before = _version(db, pipeline_id, from_version).model_dump(by_alias=True)
        after = _version(db, pipeline_id, to_version).model_dump(by_alias=True)
    changes = []
    missing = object()
    def walk(a, b, path):
        if isinstance(a, dict) and isinstance(b, dict):
            for key in sorted(a.keys() | b.keys()):
                walk(a.get(key, missing), b.get(key, missing), path + "/" + key.replace("~", "~0").replace("/", "~1"))
        elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b) and a and all(isinstance(item, dict) for item in a + b):
            for identity in ("role_id", "dataset_id", "source", "name"):
                if all(isinstance(item.get(identity), str) for item in a + b):
                    left, right = [item[identity] for item in a], [item[identity] for item in b]
                    if len(set(left)) == len(left) and left == right:
                        for i, (old, new) in enumerate(zip(a, b)): walk(old, new, path + "/" + str(i))
                        return
            if json.dumps(a, sort_keys=True) != json.dumps(b, sort_keys=True):
                changes.append({"path": path, "kind": "changed", "before_exists": True, "after_exists": True, "before": a, "after": b})
        elif a is missing or b is missing or json.dumps(a, sort_keys=True) != json.dumps(b, sort_keys=True):
            changes.append({"path": path, "kind": "added" if a is missing else "removed" if b is missing else "changed",
                            "before_exists": a is not missing, "after_exists": b is not missing,
                            "before": None if a is missing else a, "after": None if b is missing else b})
    for key in ("name", "destination", "plan", "roles"): walk(before[key], after[key], "/" + key)
    return {"pipeline_id": pipeline_id, "from_version": from_version, "to_version": to_version, "change_count": len(changes),
            "changes": changes, "note": "Configuration changes only. Paths are JSON pointers. Stable role/field lists are compared by position when their unique identifiers agree; reordered or resized lists are shown as whole values. Restore copies rules and destination, not MongoDB data."}
