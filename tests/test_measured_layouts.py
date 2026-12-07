"""Record identity and measured-layout product acceptance, with generated stock fixtures."""
from copy import deepcopy
from datetime import datetime, timezone, timedelta
import json
import os
from pathlib import Path
import uuid

from bson import BSON
from bson.codec_options import CodecOptions
from fastapi.testclient import TestClient
import pytest

from docify import physical_layouts as layouts
from docify.api import app, SESSIONS
from docify.engine import build_preview
from docify.models import ReviewPlan, TargetSchema
from docify.parsers import parse_file
from docify.record_keys import composite_key

FIXTURES = Path(os.getenv("DOCIFY_TEST_STOCK_FIXTURE_DIR", str(Path(__file__).parent / "fixtures" / "stock-quotes")))


def stock_data():
    return [(p.name, p.read_bytes()) for p in sorted(FIXTURES.glob("*.csv"))]


def stock_plan(datasets):
    return ReviewPlan(schema=TargetSchema(record_key_fields=["ticker", "date"], fields=[
        {"name": "ticker", "type": "string"}, {"name": "date", "type": "date"},
        *[{"name": f, "type": "number"} for f in ("open", "high", "low", "close")]]), reviewed=True,
        mappings=[{"dataset_id": d.id, "source": f, "target": f, "confirmed": True} for d in datasets for f in d.fields])


def stock_preview():
    datasets = [parse_file(name, raw, f"source_{i}") for i, (name, raw) in enumerate(stock_data(), 1)]
    plan = stock_plan(datasets)
    preview = build_preview(datasets, plan)
    preview["review_plan"] = plan.model_dump(by_alias=True)
    return datasets, preview


def settings(layout="grouped"):
    return {"layout": layout, "group_fields": ["ticker"], "source_key": "docify_key", "key_fields": ["ticker", "date"], "update_field": "close"}


def test_composite_identity_types_delimiters_timezones_and_stock_count():
    assert composite_key({"a": "x|y", "b": "z"}, ["a", "b"]) != composite_key({"a": "x", "b": "y|z"}, ["a", "b"])
    assert composite_key({"a": 1, "b": "01"}, ["a", "b"]) != composite_key({"a": "1", "b": "01"}, ["a", "b"])
    instant = datetime(2026, 6, 25, tzinfo=timezone.utc)
    assert composite_key({"d": instant}, ["d"]) == composite_key({"d": instant.astimezone(timezone(timedelta(hours=-4)))}, ["d"])
    for bad in (None, "", True, 1.2):
        with pytest.raises(ValueError): composite_key({"a": bad}, ["a"])
    datasets, preview = stock_preview()
    assert preview["summary"]["accepted"] == 506
    assert not preview["rejected"] and not preview["duplicates"]
    assert len({e["document"]["docify_key"] for e in preview["accepted"]}) == 506
    reversed_preview = build_preview(list(reversed(datasets)), stock_plan(datasets))
    assert {e["document"]["docify_key"] for e in preview["accepted"]} == {e["document"]["docify_key"] for e in reversed_preview["accepted"]}
    schema = TargetSchema.model_validate(preview["schema"])
    assert schema.record_key_fields == ["ticker", "date"] and schema.record_key == "docify_key"
    assert "record_key_fields" not in TargetSchema(fields=[{"name": "id"}]).model_dump()


def test_grouped_materialization_preserves_earlier_rows_and_unknown_child_fields():
    _, source = stock_preview()
    grouped = layouts.materialize(source, settings())
    assert grouped["summary"]["logical_records"] == 506 and len(grouped["accepted"]) == 5
    existing = {e["document"][layouts.GROUP_KEY]: BSON.encode(e["document"]) for e in grouped["accepted"]}
    existing = {k: BSON(v).decode(codec_options=CodecOptions(tz_aware=True)) for k, v in existing.items()}
    partial = deepcopy(source); partial["accepted"] = partial["accepted"][:1]
    identity = layouts._group_id(partial["accepted"][0]["document"], ["ticker"])
    first = existing[identity][layouts.RECORDS][0]
    first["user_note"] = "preserve"
    updated = layouts.materialize(partial, settings(), existing)
    assert len(updated["accepted"][0]["document"][layouts.RECORDS]) == 101
    assert updated["accepted"][0]["document"][layouts.RECORDS][0]["user_note"] == "preserve"
    assert updated["summary"]["logical_changes"] == 0


@pytest.mark.parametrize("changes", [{"weights": {"lookup": float("nan")}}, {"growth_factor": float("inf")}, {"group_fields": ["ticker", "ticker"]}])
def test_layout_request_rejects_invalid_settings(changes):
    with pytest.raises(ValueError):
        layouts.SelectionRequest(preview_id="a", destination={"database": "test", "collection": "quotes"}, group_fields=["ticker"], **changes) if "group_fields" not in changes else layouts.SelectionRequest(preview_id="a", destination={"database":"test", "collection":"quotes"}, **changes)


@pytest.fixture
def live(monkeypatch):
    uri = os.getenv("DOCIFY_TEST_MONGODB_URI")
    if not uri: pytest.skip("Native MongoDB acceptance is opt-in")
    from pymongo import MongoClient
    name = "docify_test_" + uuid.uuid4().hex
    monkeypatch.setenv("MONGODB_URI", uri)
    SESSIONS.clear()
    with MongoClient(uri, tz_aware=True) as mongo, TestClient(app, base_url="http://127.0.0.1") as client:
        try: yield client, mongo[name], uri
        finally: mongo.drop_database(name); SESSIONS.clear()


def ready(client, files=None):
    response = client.post("/api/analyze", files=[("files", (name, raw, "text/csv")) for name, raw in (files or stock_data())])
    assert response.status_code == 200, response.text
    analysis = response.json(); sid = analysis["session_id"]
    schema = analysis["schema"]; schema["record_key_fields"] = ["ticker", "date"]; schema["record_key"] = "docify_key"
    plan = {"schema": schema, "reviewed": True, "mappings": [{k: m[k] for k in ("dataset_id", "source", "target")} | {"confirmed": True} for m in analysis["mappings"]]}
    response = client.post(f"/api/sessions/{sid}/preview", json=plan)
    assert response.status_code == 200, response.text
    return sid, response.json()["preview_id"]


def run_import(client, sid, pid, destination):
    response = client.post(f"/api/sessions/{sid}/compare", json={"preview_id": pid, "destination": destination})
    assert response.status_code == 200, response.text
    review = response.json()
    assert review["destination_validation"]["status"] in {"passed", "no_writes"}, review
    assert review["unique_validation"]["status"] in {"passed", "no_writes"}, review
    assert all(v >= 0 for v in review["timings_seconds"].values())
    response = client.post(f"/api/sessions/{sid}/import", json={"preview_id": pid, "comparison_id": review["comparison_id"], "confirm_write": True, "confirm_changes": True})
    assert response.status_code == 200, response.text
    result = response.json(); assert result["complete"], result
    assert "total_seconds" in result["timings_seconds"]
    history = client.get(f"/api/imports/{result['run_id']}").json()
    assert "timings_seconds" in history["report"]
    return result


@pytest.mark.parametrize("grouped", [False, True])
def test_native_506_first_import_zero_write_replay_one_quote_update(live, grouped):
    client, database, uri = live
    destination = {"database": database.name, "collection": "quotes"}
    sid, pid = ready(client)
    if grouped:
        preview = SESSIONS[sid]["previews"][pid]
        SESSIONS[sid]["previews"][pid] = layouts.materialize(preview, settings())
    first = run_import(client, sid, pid, destination)
    assert first["inserted"] == (5 if grouped else 506)
    assert database.quotes.count_documents({}) == (5 if grouped else 506)
    replay = run_import(client, sid, pid, destination)
    assert replay["attempted"] == replay["inserted"] == replay["modified"] == 0
    files = stock_data(); name, raw = files[0]
    lines = raw.decode().splitlines(); cells = lines[1].split(","); cells[-1] = str(float(cells[-1]) + 1); lines[1] = ",".join(cells)
    # Only one quote is uploaded; all other destination quotes must survive.
    changed = ("\n".join(lines[:2]) + "\n").encode()
    sid2, pid2 = ready(client, [(name, changed)])
    result = run_import(client, sid2, pid2, destination)
    assert result["attempted"] == result["modified"] == 1 and result["inserted"] == 0
    if grouped:
        source = layouts.canonical(SESSIONS[sid]["previews"][pid])
        assert len(layouts._facts(database.quotes, source, settings())) == 506
        assert result["logical_changes"] == 1
    else:
        assert database.quotes.count_documents({}) == 506
        indexes = list(database.quotes.list_indexes())
        assert any(i.get("unique") and list(i["key"]) == ["ticker", "date"] for i in indexes)


def test_native_measure_selects_minimum_checks_equivalence_and_leaves_destination(live):
    client, database, uri = live
    database.destination.insert_one({"sentinel": True})
    before = database.destination.find_one({})
    sid, pid = ready(client)
    payload = {"preview_id": pid, "destination": {"database": database.name, "collection": "new_quotes"}, "group_fields": ["ticker"], "update_field": "close", "confirm_temporary_writes": True, "iterations": 3}
    response = client.post(f"/api/sessions/{sid}/select-layout", json=payload)
    assert response.status_code == 200, response.text
    result = response.json(); report = result["report"]
    assert report["goal"] == "workload" and report["logical_records"] == 506
    assert len(report["candidates"]) == 2 and all(len(c["trials"]) == 3 for c in report["candidates"])
    winner = min(report["candidates"], key=lambda c: c["score_ms"])
    assert report["selected"]["layout"] == winner["layout"]
    assert result["preview"]["layout"] == report["selected"]
    assert database.destination.find_one({}) == before
    assert database.list_collection_names() == ["destination"]
    assert report["temporary_collections_removed"]
    assert client.get(f"/api/sessions/{sid}/layout-report").status_code == 200
    # Save flat-source pipelines, including keys and selected representation.
    saved = client.post(f"/api/sessions/{sid}/pipelines", json={"preview_id": result["preview"]["preview_id"], "name": "Stock quotes", "destination": payload["destination"]})
    assert saved.status_code == 200, saved.text
    saved = saved.json()
    assert saved["plan"]["assembly"] == "append"
    assert saved["plan"]["physical_layout"] == report["selected"]
    assert saved["plan"]["sources"][0]["schema"]["record_key_fields"] == ["ticker", "date"]


def test_native_insert_workload_cleanup_and_growth_exclusion(live):
    client, database, uri = live
    _, source = stock_preview()
    request = layouts.SelectionRequest(preview_id="test", destination={"database": database.name, "collection": "quotes"},
        group_fields=["ticker"], update_field="close", confirm_temporary_writes=True, iterations=3,
        weights={"lookup": 0., "group_read": 0., "summary": 0., "update": 0., "insert": 1.}, growth_factor=100.)
    report = layouts.measure(source, request, database)
    assert report["candidates"][0]["eligible"]
    assert not report["candidates"][1]["eligible"]
    assert not database.list_collection_names()


def test_native_compound_unique_existing_collision_blocks_import(live):
    client, database, uri = live
    sid, pid = ready(client)
    example = SESSIONS[sid]["previews"][pid]["accepted"][0]["document"]
    legacy = {"ticker": example["ticker"], "date": example["date"]}
    database.quotes.insert_many([{**legacy, "docify_key": "old1"}, {**legacy, "docify_key": "old2"}])
    response = client.post(f"/api/sessions/{sid}/compare", json={"preview_id": pid, "destination": {"database": database.name,"collection":"quotes"}})
    assert response.status_code == 200, response.text
    review = response.json(); assert review["unique_validation"]["status"] == "blocked"
    assert any(i["kind"] == "index_build" for i in review["unique_validation"]["issues"])
    response = client.post(f"/api/sessions/{sid}/import", json={"preview_id":pid,"comparison_id":review["comparison_id"],"confirm_write":True,"confirm_changes":True})
    assert response.status_code == 409
    assert database.quotes.count_documents({}) == 2


def test_native_grouped_concurrent_change_is_not_overwritten(live):
    client, database, uri = live
    sid, pid = ready(client)
    SESSIONS[sid]["previews"][pid] = layouts.materialize(SESSIONS[sid]["previews"][pid],settings())
    destination = {"database":database.name,"collection":"quotes"}
    run_import(client,sid,pid,destination)
    # New incoming quote changes one business value, then destination changes after comparison.
    canonical = layouts.canonical(SESSIONS[sid]["previews"][pid]); canonical["accepted"][0]["document"]["close"] += 1
    SESSIONS[sid]["previews"][pid] = layouts.materialize(canonical,settings())
    review = client.post(f"/api/sessions/{sid}/compare",json={"preview_id":pid,"destination":destination}).json()
    group = database.quotes.find_one({"ticker":"AAA"})
    database.quotes.update_one({"_id":group["_id"]},{"$set":{f"{layouts.RECORDS}.0.close": 999.}})
    response = client.post(f"/api/sessions/{sid}/import",json={"preview_id":pid,"comparison_id":review["comparison_id"],"confirm_write":True,"confirm_changes":True})
    assert response.status_code == 409, response.text
    assert database.quotes.find_one({"_id":group["_id"]})[layouts.RECORDS][0]["close"] == 999.


def test_native_layout_measurement_failure_cleans_only_owned_collections(live, monkeypatch):
    client,database,uri=live
    database.sentinel.insert_one({"keep":True})
    _,source=stock_preview()
    request=layouts.SelectionRequest(preview_id="x",destination={"database":database.name,"collection":"quotes"},group_fields=["ticker"],update_field="close",confirm_temporary_writes=True,iterations=3)
    def fail(*args): raise ValueError("Injected operation failure")
    monkeypatch.setattr(layouts,"_operation",fail)
    with pytest.raises(ValueError,match="Injected operation failure"): layouts.measure(source,request,database)
    assert database.list_collection_names() == ["sentinel"]


def test_native_database_import_goal_and_existing_layout_guard(live):
    client,database,uri=live
    _,source=stock_preview()
    request=layouts.SelectionRequest(preview_id="x",destination={"database":database.name,"collection":"quotes"},group_fields=["ticker"],goal="database-import",confirm_temporary_writes=True,iterations=3)
    report=layouts.measure(source,request,database)
    assert all(t["weighted_ms"] == t["database_import_ms"] and not t["operation_ms"] for c in report["candidates"] for t in c["trials"])
    assert report["input_sha256"]
    destination=request.destination.model_dump(); layouts.catalog_write(uri,destination,settings("grouped"))
    with pytest.raises(ValueError,match="different saved layout"):
        layouts.prepare_destination(layouts.materialize(source,settings("flat")),database.quotes,uri,destination)


def test_composite_merge_preserves_conflicts_for_user_review():
    from docify.merge import build_merge_preview
    from docify.models import MergePlan
    dataset=parse_file("same.csv",b"ticker,date,close\nA,2026-01-01,1\nA,2026-01-01,2", "main")
    schema={"record_key_fields":["ticker","date"],"fields":[{"name":"ticker"},{"name":"date","type":"date"},{"name":"close","type":"number"}]}
    plan=MergePlan(main_dataset_id="main",reviewed=True,sources=[{"dataset_id":"main","schema":schema,"mappings":[{"dataset_id":"main","source":f,"target":f,"confirmed":True} for f in dataset.fields]}])
    result=build_merge_preview([dataset],plan)
    assert result["summary"]["unresolved_conflicts"] == 1 and not result["accepted"]


def test_grouping_must_be_part_of_immutable_record_identity():
    _,source=stock_preview()
    unsafe=settings(); unsafe["group_fields"]=["other_label"]
    source["schema"]["fields"].append({"name":"other_label","type":"string"})
    for e in source["accepted"]: e["document"]["other_label"]="mutable"
    with pytest.raises(ValueError,match="immutable record identity"):
        layouts.materialize(source,unsafe)


def test_native_cleanup_preserves_replaced_temporary_collection(live,monkeypatch):
    client,database,uri=live
    _,source=stock_preview()
    replaced=[]
    def replace(collection,*args):
        name=collection.name
        database.drop_collection(name)
        database.create_collection(name)
        database[name].insert_one({"replacement":True})
        replaced.append(name)
        raise ValueError("Injected replacement")
    monkeypatch.setattr(layouts,"_operation",replace)
    request=layouts.SelectionRequest(preview_id="x",destination={"database":database.name,"collection":"quotes"},group_fields=["ticker"],update_field="close",confirm_temporary_writes=True,iterations=3)
    with pytest.raises(ValueError,match="cleanup needs attention"):
        layouts.measure(source,request,database)
    assert len(replaced)==1 and database[replaced[0]].find_one({"replacement":True})


def ticker_only_preview(datasets=None):
    from docify.models import ReviewPlan
    datasets = datasets or [parse_file(name, raw, f"source_{i}") for i,(name,raw) in enumerate(stock_data(),1)]
    data=stock_plan(datasets).model_dump(by_alias=True)
    data["schema"].pop("record_key_fields");data["schema"]["record_key"]="ticker"
    plan=ReviewPlan.model_validate(data)
    result=build_preview(datasets,plan)
    result["review_plan"]=plan.model_dump(by_alias=True)
    return datasets,result


def test_recover_all_original_rows_before_measurement():
    from docify.identity_review import prepare_identity
    datasets,broken=ticker_only_preview()
    assert len(broken["accepted"])==5 and len(broken["rejected"])==501
    fixed,report=prepare_identity(datasets,broken,["ticker"])
    assert report["selected_fields"]==["ticker","date"] and report["recovered_records"]==501
    assert fixed["summary"]["accepted"]==506 and not fixed["rejected"]
    assert broken["summary"]["accepted"]==5  # Rebuild is isolated until it succeeds.
    assert fixed["review_plan"]["schema"]["record_key_fields"]==["ticker","date"]


def test_do_not_invent_keys_for_contradictory_observations():
    from docify.identity_review import prepare_identity
    data=parse_file("contradictions.csv",b"ticker,date,close\nAAA,2025-01-01,10\nAAA,2025-01-01,20", "source_1")
    schema={"record_key":"ticker","fields":[{"name":"ticker","required":True,"nullable":False},{"name":"date","type":"date"},{"name":"close","type":"number"}]}
    plan=ReviewPlan(schema=schema,reviewed=True,mappings=[{"dataset_id":data.id,"source":f,"target":f,"confirmed":True} for f in data.fields])
    result=build_preview([data],plan);result["review_plan"]=plan.model_dump(by_alias=True)
    with pytest.raises(ValueError,match="No complete, consistent"):
        prepare_identity([data],result,["ticker"])
    schema["record_key"]="docify_key";schema["record_key_fields"]=["ticker","date"]
    plan=ReviewPlan(schema=schema,reviewed=True,mappings=plan.mappings)
    result=build_preview([data],plan);result["review_plan"]=plan.model_dump(by_alias=True)
    with pytest.raises(ValueError,match="selected composite identity"):
        prepare_identity([data],result,["ticker"])


def test_generic_identity_discovery_and_conversion_rejections():
    from docify.identity_review import prepare_identity
    dataset=parse_file("sensors.csv",b"sensor_code,observed_at,value\nS1,2025-01-01,1\nS1,2025-01-02,2\nS1,2025-01-03,bad", "source_1")
    schema={"record_key":"sensor_code","fields":[{"name":"sensor_code","required":True,"nullable":False},{"name":"observed_at","type":"date"},{"name":"value","type":"number"}]}
    plan=ReviewPlan(schema=schema,reviewed=True,mappings=[{"dataset_id":dataset.id,"source":f,"target":f,"confirmed":True} for f in dataset.fields])
    result=build_preview([dataset],plan);result["review_plan"]=plan.model_dump(by_alias=True)
    fixed,report=prepare_identity([dataset],result,["sensor_code"])
    assert report["selected_fields"]==["sensor_code","observed_at"]
    assert fixed["summary"]=={"total":3,"accepted":2,"rejected":1,"duplicates":0}
    assert fixed["rejected"][0]["errors"][0]["code"]=="conversion"


def test_native_measuring_bad_key_recovers_506_and_imports_complete_batch(live):
    client,database,uri=live
    sid,pid=ready(client)
    datasets,broken=ticker_only_preview(SESSIONS[sid]["datasets"])
    SESSIONS[sid]["previews"][pid]=broken
    request={"preview_id":pid,"destination":{"database":database.name,"collection":"quotes"},"group_fields":["ticker"],"update_field":"close","iterations":3,"confirm_temporary_writes":True}
    response=client.post(f"/api/sessions/{sid}/select-layout",json=request)
    assert response.status_code==200,response.text
    data=response.json();report=data["report"];preview=data["preview"]
    assert report["logical_records"]==506 and report["identity_review"]["recovered_records"]==501
    assert report["identity_review"]["selected_fields"]==["ticker","date"]
    assert preview["summary"]["logical_records"]==506 and preview["summary"]["rejected"]==0
    assert all(len(c["trials"])==3 for c in report["candidates"] if c["eligible"])
    assert preview["source_schema"]["record_key_fields"]==["ticker","date"]
    result=run_import(client,sid,preview["preview_id"],request["destination"])
    assert result["logical_records"]==506
    replay=run_import(client,sid,preview["preview_id"],request["destination"])
    assert replay["attempted"]==0


def test_native_filtered_key_conflicts_cannot_be_timed_directly(live):
    _,database,_=live
    _,broken=ticker_only_preview()
    request=layouts.SelectionRequest(preview_id="x",destination={"database":database.name,"collection":"quotes"},group_fields=["ticker"],update_field="close",confirm_temporary_writes=True,iterations=3)
    with pytest.raises(ValueError,match="silently excluded"):
        layouts.measure(broken,request,database)
    assert not database.list_collection_names()


def test_native_identity_change_preserves_existing_destination(live):
    client,database,uri=live
    database.quotes.create_index("ticker",unique=True)
    database.quotes.insert_one({"ticker":"AAA","old":True})
    before=database.quotes.find_one({})
    sid,pid=ready(client)
    _,broken=ticker_only_preview(SESSIONS[sid]["datasets"]);SESSIONS[sid]["previews"][pid]=broken
    response=client.post(f"/api/sessions/{sid}/select-layout",json={"preview_id":pid,"destination":{"database":database.name,"collection":"quotes"},"group_fields":["ticker"],"update_field":"close","iterations":3,"confirm_temporary_writes":True})
    assert response.status_code==200,response.text
    data=response.json();assert data["report"]["applied_to_preview"] and data["report"]["destination_changed"]
    assert data["destination"]["collection"] != "quotes"
    assert data["preview"]["summary"]["logical_records"]==506 and not data["preview"]["rejected"]
    assert database.quotes.count_documents({})==1 and database.quotes.find_one({})==before


@pytest.mark.parametrize("grouped_identity", [False, True])
def test_discover_identity_when_no_key_was_configured(grouped_identity):
    from docify.identity_review import prepare_identity
    if grouped_identity:
        datasets,_=stock_preview(); raw=stock_plan(datasets).model_dump(by_alias=True)
        raw["schema"].pop("record_key_fields");raw["schema"]["record_key"]=None
        plan=ReviewPlan.model_validate(raw); groups=["ticker"]
    else:
        datasets=[parse_file("items.csv",b"item_id,value\nA,1\nB,2", "source_1")]
        plan=ReviewPlan(schema={"fields":[{"name":"item_id"},{"name":"value","type":"number"}]},reviewed=True,mappings=[{"dataset_id":"source_1","source":f,"target":f,"confirmed":True} for f in datasets[0].fields]);groups=["item_id"]
    source=build_preview(datasets,plan);source["review_plan"]=plan.model_dump(by_alias=True)
    rebuilt,report=prepare_identity(datasets,source,groups)
    assert report["changed"] and not report["previous_fields"]
    assert rebuilt["schema"]["record_key"] == ("docify_key" if grouped_identity else "item_id")
    assert len(rebuilt["accepted"])==len(source["accepted"]) and not rebuilt["rejected"]


def test_native_optimizer_chooses_grouping_and_prepares_import_automatically(live):
    client,database,uri=live
    database.students_v02.create_index("student_id",unique=True)
    database.students_v02.insert_one({"student_id":"keep-me","unrelated":True})
    original=database.students_v02.find_one({}); old_indexes=list(database.students_v02.list_indexes())
    sid,pid=ready(client)
    request={"preview_id":pid,"destination":{"database":database.name,"collection":"students_v02"},"auto_grouping":True,"group_fields":["ticker"],"update_field":"close","iterations":3,"confirm_temporary_writes":True}
    response=client.post(f"/api/sessions/{sid}/select-layout",json=request)
    assert response.status_code==200,response.text
    data=response.json(); report=data["report"]; preview=data["preview"]; review=data["comparison"]
    assert report["applied_to_preview"] and report["destination_changed"]
    assert data["destination"]["collection"].startswith("students_v02_optimized_")
    assert report["workload_group_fields"]==["ticker"]
    eligible=[c for c in report["candidates"] if c["eligible"]]
    assert {tuple(c["group_fields"]) for c in eligible if c["layout"]=="grouped"}=={("ticker",),("date",)}
    assert report["selected"]==min(eligible,key=lambda c:c["score_ms"])["settings"]
    assert all(c["settings"]["read_group_fields"]==["ticker"] for c in eligible)
    assert review["preview_id"]==preview["preview_id"] and review["destination"]==data["destination"]
    assert preview["summary"]["logical_records"]==506 and review["summary"]["new"]==preview["summary"]["accepted"]
    assert review["destination_validation"]["status"]==review["unique_validation"]["status"]=="passed"
    assert database.list_collection_names()==["students_v02"]  # Real import has not happened.
    response=client.post(f"/api/sessions/{sid}/import",json={"preview_id":preview["preview_id"],"comparison_id":review["comparison_id"],"confirm_changes":True,"confirm_write":True})
    assert response.status_code==200,response.text
    assert response.json()["complete"] and response.json()["logical_records"]==506
    destination=database[data["destination"]["collection"]]
    source=layouts.canonical(SESSIONS[sid]["previews"][preview["preview_id"]])
    assert len(layouts._facts(destination,source,report["selected"]))==506
    assert database.students_v02.find_one({})==original and list(database.students_v02.list_indexes())==old_indexes
    assert layouts.choose_destination(database,data["destination"],report["selected"],source,uri)==data["destination"]
    replay=run_import(client,sid,preview["preview_id"],data["destination"])
    assert replay["attempted"]==0


def test_native_automatic_grouping_uses_equivalent_insert_operations(live):
    _,database,_=live;_,source=stock_preview()
    request=layouts.SelectionRequest(preview_id="x",destination={"database":database.name,"collection":"quotes"},auto_grouping=True,group_fields=["ticker"],update_field="close",confirm_temporary_writes=True,iterations=3,weights={"lookup":0.,"group_read":0.,"summary":0.,"update":0.,"insert":1.})
    report=layouts.measure(source,request,database)
    assert len([c for c in report["candidates"] if c["eligible"]])==3
    assert all(t["operation_ms"]["insert"]>=0 for c in report["candidates"] if c["eligible"] for t in c["trials"])
    assert not database.list_collection_names()


def test_native_failed_automatic_check_keeps_optimized_import_disabled(live,monkeypatch):
    import docify.api as api_module
    client,database,_=live;sid,pid=ready(client)
    def fail(*args,**kwargs):raise ValueError("Injected destination check failure")
    monkeypatch.setattr(api_module,"attach_preflight",fail)
    response=client.post(f"/api/sessions/{sid}/select-layout",json={"preview_id":pid,"destination":{"database":database.name,"collection":"quotes"},"group_fields":["ticker"],"update_field":"close","iterations":3,"confirm_temporary_writes":True})
    assert response.status_code==200,response.text
    data=response.json();assert data["comparison_error"]["status"]==400 and "comparison" not in data
    response=client.post(f"/api/sessions/{sid}/import",json={"preview_id":data["preview"]["preview_id"],"confirm_write":True,"confirm_changes":True})
    assert response.status_code==409,response.text
    assert not database.list_collection_names()
