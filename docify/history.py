"""Local, durable import journal. Connection settings never enter this store."""
from __future__ import annotations

import json
import os
import re
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

OWNER=uuid.uuid4().hex
STATUSES={"running","completed","partial","failed","blocked","uncertain","interrupted"}
COUNT_KEYS=("compared","attempted","inserted","matched","modified","upserted","unchanged","concurrent_conflicts")


class HistoryError(Exception):
    pass


def _now():return datetime.now(timezone.utc).isoformat()


def _path():
    root=Path(os.getenv("DOCIFY_STATE_DIR",str(Path.cwd()/"docify_state"))).expanduser().resolve()
    return root/"history.sqlite3"


@contextmanager
def _connection():
    connection=None
    try:
        path=_path();path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
        descriptor=os.open(path,os.O_CREAT|os.O_RDWR,0o600);os.close(descriptor)
        connection=sqlite3.connect(path,timeout=5)
        connection.row_factory=sqlite3.Row
        with connection:
            connection.execute("""CREATE TABLE IF NOT EXISTS imports (
                run_id TEXT PRIMARY KEY, owner TEXT NOT NULL, started_at TEXT NOT NULL, finished_at TEXT,
                status TEXT NOT NULL, metadata TEXT NOT NULL, counts TEXT NOT NULL DEFAULT '{}',
                report TEXT NOT NULL DEFAULT '{}', failures TEXT NOT NULL DEFAULT '[]')""")
            connection.execute("""UPDATE imports SET status='interrupted',finished_at=?,
                report=? WHERE status='running' AND owner<>?""",
                (_now(),json.dumps({"message":"The server stopped before recording the outcome. Compare with MongoDB before retrying.",
                                   "acknowledgement_uncertain":True}),OWNER))
        yield connection
    except (OSError,sqlite3.Error,ValueError,TypeError) as error:
        raise HistoryError("Import history is unavailable; check the local state directory and disk space") from error
    finally:
        if connection is not None:connection.close()


def _identifier(run_id):
    if not re.fullmatch(r"[a-f0-9]{32}",run_id):raise ValueError("Invalid import identifier")


def start_run(metadata):
    run_id=uuid.uuid4().hex
    # Only named metadata fields are accepted; never persist a session or request object.
    allowed={key:metadata.get(key) for key in ("destination","pipeline","preview_id","mode","record_key","accepted","plan_hash","destination_validation","unchecked_validation_confirmed","unique_validation","unchecked_indexes_confirmed","matching","layout")}
    with _connection() as db,db:
        db.execute("INSERT INTO imports(run_id,owner,started_at,status,metadata) VALUES(?,?,?,?,?)",
                   (run_id,OWNER,_now(),"running",json.dumps(allowed,ensure_ascii=False,allow_nan=False)))
    return run_id


def public_report(report):
    return {**report,"failed":[{key:value for key,value in item.items() if key!="document"} for item in report.get("failed",[])]}


def finish_run(run_id,report,status=None):
    _identifier(run_id)
    if status is None:
        acknowledged=sum(report.get(key,0) for key in ("inserted","matched","upserted"))
        status=("uncertain" if report.get("acknowledgement_uncertain") else "completed" if report.get("complete")
                else "partial" if acknowledged else "failed")
    if status not in STATUSES-{"running"}:raise ValueError("Invalid import outcome")
    counts={key:report.get(key,0) for key in COUNT_KEYS}
    counts["failed"]=len(report.get("failed",[]))
    counts["known"]=report.get("counts_known",True)
    failures=report.get("failed",[])
    with _connection() as db,db:
        result=db.execute("UPDATE imports SET finished_at=?,status=?,counts=?,report=?,failures=? WHERE run_id=? AND status='running'",
             (_now(),status,json.dumps(counts),json.dumps(public_report(report),ensure_ascii=False,allow_nan=False),
              json.dumps(failures,ensure_ascii=False,allow_nan=False),run_id))
        if result.rowcount!=1:raise HistoryError("Import history entry could not be completed")


def _summary(row):
    return {"run_id":row["run_id"],"started_at":row["started_at"],"finished_at":row["finished_at"],
            "status":row["status"],**json.loads(row["metadata"]),"counts":json.loads(row["counts"])}


def list_runs(limit=50,offset=0):
    if not 1<=limit<=100 or not 0<=offset<=1_000_000:raise ValueError("Invalid history page")
    if not _path().is_file():return {"imports":[],"total":0,"next_offset":None}
    with _connection() as db:
        total=db.execute("SELECT COUNT(*) FROM imports").fetchone()[0]
        rows=db.execute("SELECT run_id,started_at,finished_at,status,metadata,counts FROM imports ORDER BY rowid DESC LIMIT ? OFFSET ?",(limit,offset)).fetchall()
    return {"imports":[_summary(row) for row in rows],"total":total,"next_offset":offset+limit if offset+limit<total else None}


def get_run(run_id,*,include_failures=False):
    _identifier(run_id)
    if not _path().is_file():raise FileNotFoundError("Import history entry was not found")
    with _connection() as db:
        row=db.execute("SELECT * FROM imports WHERE run_id=?",(run_id,)).fetchone()
    if row is None:raise FileNotFoundError("Import history entry was not found")
    report=json.loads(row["report"])
    failed=report.get("failed",[])
    result={**_summary(row),"report":{**report,"failed":failed[:100]},"sample_limit":100}
    if include_failures:result["failed_records"]=json.loads(row["failures"])
    return result
