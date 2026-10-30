import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from docify import history


def metadata():
    return {"destination":{"database":"demo","collection":"students"},"pipeline":{"id":"a"*32,"name":"Students","version":2},
            "mode":"merge","preview_id":"preview","record_key":"student_id","accepted":2,"plan_hash":"hash"}


def test_empty_history_does_not_create_a_database():
    assert history.list_runs()=={"imports":[],"total":0,"next_offset":None}
    assert not history._path().exists()


def test_persistence_metadata_allowlist_and_private_file_mode():
    run=history.start_run({**metadata(),"uri":"mongodb://user:secret-password@private-host","rows":[{"private":"not saved"}]})
    assert history.get_run(run)["status"]=="running"
    history.finish_run(run,{"complete":True,"inserted":2,"unchanged":1,"failed":[]})
    data=history.get_run(run)
    assert data["status"]=="completed" and data["counts"]["inserted"]==2
    assert history._path().stat().st_mode&0o777==0o600
    assert "secret-password" not in history._path().read_bytes().decode(errors="ignore")
    assert "rows" not in json.dumps(data)


@pytest.mark.parametrize("report,status",[
    ({"complete":True,"attempted":0,"unchanged":3},"completed"),
    ({"complete":False,"inserted":1,"failed":[{"key":"two","document":{"id":"two"}}]},"partial"),
    ({"complete":False,"failed":[{"key":"one","document":{"id":"one"}}]},"failed"),
    ({"complete":False,"inserted":1,"acknowledgement_uncertain":True},"uncertain"),
])
def test_outcomes_are_distinguished(report,status):
    run=history.start_run(metadata());history.finish_run(run,report)
    assert history.get_run(run)["status"]==status


def test_pagination_and_full_failure_export_exceed_display_limit():
    runs=[]
    for _ in range(3):
        run=history.start_run(metadata());history.finish_run(run,{"complete":True});runs.append(run)
    page=history.list_runs(2)
    assert [r["run_id"] for r in page["imports"]]==runs[:0:-1]
    assert page["next_offset"]==2 and history.list_runs(2,2)["imports"][0]["run_id"]==runs[0]
    failed=[{"key":str(i),"code":121,"source":{},"document":{"id":str(i)}} for i in range(101)]
    run=history.start_run(metadata());history.finish_run(run,{"complete":False,"failed":failed})
    detail=history.get_run(run)
    assert len(detail["report"]["failed"])==100 and detail["counts"]["failed"]==101
    assert all("document" not in item for item in detail["report"]["failed"])
    assert len(history.get_run(run,include_failures=True)["failed_records"])==101


def test_completed_history_survives_new_process_and_running_becomes_interrupted():
    completed=history.start_run(metadata());history.finish_run(completed,{"complete":True,"inserted":1})
    running=history.start_run(metadata())
    command="from docify.history import list_runs;import json;print(json.dumps(list_runs()))"
    result=subprocess.run([sys.executable,"-c",command],env=os.environ,capture_output=True,text=True,check=True)
    rows={r["run_id"]:r for r in json.loads(result.stdout)["imports"]}
    assert rows[completed]["status"]=="completed" and rows[running]["status"]=="interrupted"
    assert history.get_run(running)["report"]["acknowledgement_uncertain"]


def test_history_write_failure_has_no_private_path_in_public_message(monkeypatch):
    def fail(*args,**kwargs):raise OSError("secret-password private-path")
    monkeypatch.setattr(history.os,"open",fail)
    with pytest.raises(history.HistoryError) as caught:history.start_run(metadata())
    assert "secret-password" not in str(caught.value) and "private-path" not in str(caught.value)


@pytest.mark.parametrize("run_id",["../escape","x"*32,"/tmp/history",""])
def test_identifiers_cannot_escape_or_inject_queries(run_id):
    with pytest.raises(ValueError):history.get_run(run_id)
