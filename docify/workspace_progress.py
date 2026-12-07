"""Small process-local progress snapshots; durable outcomes stay in history."""
from __future__ import annotations

import time


def start(session, operation, lock):
    with lock:
        if session.get("progress", {}).get("status") == "running":
            raise ValueError("Another comparison or import is running for this session")
        snapshot = {"operation": operation, "stage": "Connecting to MongoDB", "status": "running",
                    "started": time.monotonic(), "updated": time.monotonic()}
        session["progress"] = snapshot

    def update(stage, **counts):
        with lock:
            if session.get("progress") is snapshot:
                snapshot.update(stage=stage, updated=time.monotonic(), **counts)
    return update


def finish(session, status, lock):
    with lock:
        snapshot = session.get("progress")
        if snapshot:
            snapshot.update(status=status, finished=time.monotonic())


def public(session, lock):
    with lock:
        snapshot = dict(session.get("progress", {}))
    if not snapshot:
        return {"status": "idle"}
    end = snapshot.get("finished", time.monotonic())
    snapshot["elapsed_seconds"] = round(max(0., end - snapshot["started"]), 1)
    for key in ("started", "updated", "finished"):
        snapshot.pop(key, None)
    return snapshot
