"""Practical benchmark contracts; native runs require an explicit local mongod binary."""
from contextlib import closing
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
import json
import os
import socket
import subprocess
import sys
import time
import uuid

import pytest

from docify.benchmark_support import file_sha,read_json,write_json
from docify.matching_model import digest
from docify.workload_data import (ALIASES,FIELDS,School,build_stage,canonical_rows,load_school,oracle_mappings,prepare_school,source_rows)
from docify.workload_design import LAYOUTS,choose_design,describe_stage
from docify.workload_mapping import mapping_cases,resolve_mapping,run_mapper
from docify.workload_mongo import OwnedDatabase,benchmark_client,readonly_stage
from docify.workload_plan import prepare_database_plan,read_database_plan
from docify.workload_queries import oracle,parameters
from docify.workload_runner import benchmark_database
from docify.workload_suite import database_suite


@pytest.fixture
def corpus(tmp_path):
    output=tmp_path/'school';prepare_school(output=output,rows=100)
    path=output/'manifest.json';data,_=load_school(path)
    return path,data


@pytest.fixture
def stage(tmp_path,corpus):
    manifest,corpus=corpus;path=tmp_path/'canonical.sqlite'
    facts=build_stage(manifest,corpus,oracle_mappings(corpus),path)
    return path,facts


@pytest.fixture
def plan(tmp_path,corpus):
    manifest,_=corpus;output=tmp_path/'plan'
    prepare_database_plan(manifest,model_paths=[],encoder_path=None,output=output)
    return output/'plan.json'


def test_generated_corpus_determinism_scaling_and_disjoint_reference(tmp_path,corpus):
    manifest,data=corpus
    again=tmp_path/'again';prepare_school(output=again,rows=100)
    assert manifest.read_bytes()==(again/'manifest.json').read_bytes()
    for name in FIELDS:assert len(list(source_rows(manifest,data,name)))==getattr(data.config,name)
    cases,entries=mapping_cases(manifest,data)
    assert all(c.labels=={} for c in cases)
    source=entries['source-students.csv'].decode();reference=entries['reference-students.csv'].decode()
    assert 'S0000000042_' in source and 'S0000000042_' not in reference
    other=School(enrollments=100,seed=43)
    assert next(canonical_rows(other,'students'))!=next(canonical_rows(data.config,'students'))
    with pytest.raises(ValueError,match='new'):prepare_school(output=manifest.parent)


@pytest.mark.parametrize('kwargs',[{'rows':True},{'rows':99},{'rows':1000001},{'seed':-1},{'variant':'invented'},{'distribution':'invented'}])
def test_generator_rejects_invalid_budgets(tmp_path,kwargs):
    with pytest.raises(ValueError):prepare_school(output=tmp_path/'school',**kwargs)
    assert not (tmp_path/'school').exists()


@pytest.mark.parametrize('change',['bytes','path','header','count','version','extra','symlink'])
def test_manifest_and_source_identity_are_checked(corpus,tmp_path,change):
    path,_=corpus;raw=read_json(path)
    if change=='bytes':(path.parent/'students.csv').write_text('not the original source')
    elif change=='symlink':
        source=path.parent/'students.csv';target=tmp_path/'outside.csv';source.rename(target);source.symlink_to(target)
    elif change=='path':raw['sources']['students']['path']='../outside.csv'
    elif change=='header':raw['sources']['students']['headers'][0]='other'
    elif change=='count':raw['sources']['students']['rows']+=1
    elif change=='version':raw['format_version']=True
    else:raw['unexpected']='field'
    write_json(path,raw)
    with pytest.raises(ValueError):load_school(path)


def test_stage_checks_all_facts_types_and_relationships(corpus,tmp_path,stage):
    path,facts=stage
    assert facts['counts']=={'students':20,'courses':10,'enrollments':100}
    manifest,data=corpus;mapping=oracle_mappings(data);mapping['enrollments'][1],mapping['enrollments'][2]=mapping['enrollments'][2],mapping['enrollments'][1]
    with pytest.raises(ValueError,match='facts'):build_stage(manifest,data,mapping,tmp_path/'wrong.sqlite')
    with closing(readonly_stage(path)) as connection:
        with pytest.raises(Exception):connection.execute("DELETE FROM students")
        for query in ('student_lookup','transcript','roster','term_summary'):
            p=parameters(connection,data.config,query,0);result=oracle(connection,query,p)
            assert result and parameters(connection,data.config,query,0)==p
        profile=describe_stage(connection)
    assert choose_design(profile,'student-read')['layout']=='student-embedded'
    assert choose_design(profile,'course-read')['layout']=='course-embedded'
    assert choose_design(profile,'write-heavy')['layout']=='referenced'
    assert choose_design(profile,'student-read')==choose_design(deepcopy(profile),'student-read')
    profile['eligible']['student-embedded']=False
    assert choose_design(profile,'student-read')['layout']=='referenced'


def test_explicit_child_budget_marks_layout_ineligible(stage):
    with closing(readonly_stage(stage[0])) as connection:profile=describe_stage(connection,max_children=1)
    assert not profile['eligible']['student-embedded'] and not profile['eligible']['course-embedded']
    assert profile['eligible']['referenced']


def test_mapper_uses_model_outputs_and_assistance_is_explicit(corpus,tmp_path,monkeypatch):
    import docify.workload_mapping as module
    manifest,data=corpus;cases,entries=mapping_cases(manifest,data)
    model=SimpleNamespace(definition=SimpleNamespace(kind='tfidf',threshold=.6),sha256='a'*64)
    def scores(*args,**kwargs):
        return {case.spec.table_name:{(i,j):.99 if j==(1-i if i<2 else i) else .01 for i in range(len(case.left_headers)) for j in range(len(case.right_headers))} for case in cases}
    monkeypatch.setattr(module,'score_benchmark_model',scores)
    mapping,raw=run_mapper(cases,entries,model,encoder_path=None)
    assert raw['incorrect']==6 and raw['oracle_corrections']==0 and not raw['oracle_assisted']
    with pytest.raises(ValueError):build_stage(manifest,data,mapping,tmp_path/'raw.sqlite')
    corrected,review=run_mapper(cases,entries,model,encoder_path=None,oracle_assisted=True)
    assert review['incorrect']==6 and review['oracle_corrections']==6 and review['oracle_assisted']
    build_stage(manifest,data,corrected,tmp_path/'corrected.sqlite')


def test_mapping_threshold_abstention_and_collision_resolution(corpus):
    cases,_=mapping_cases(*corpus);case=cases[0]
    scores={(i,j):.9 if j==0 else .1 for i in range(4) for j in range(4)}
    mapping,details=resolve_mapping(case,scores,.6,0.)
    assert mapping[0]=='student_id' and all(mapping[i] is None for i in (1,2,3))
    assert details[1]['reason']=='target-collision'
    mapping,_=resolve_mapping(case,scores,.95,0.)
    assert all(value is None for value in mapping.values())


def test_aliases_retain_exact_generator_truth(tmp_path):
    root=tmp_path/'aliases';prepare_school(output=root,rows=100,variant='aliases',distribution='skewed')
    corpus,_=load_school(root/'manifest.json')
    assert corpus.sources['enrollments'].headers==list(ALIASES['enrollments'])
    facts=build_stage(root/'manifest.json',corpus,oracle_mappings(corpus),tmp_path/'a.sqlite')
    assert facts['counts']['enrollments']==100


@pytest.mark.parametrize('change',['checksum','stage','path','layout','indexes','implementation','workload'])
def test_plan_freezes_sources_stages_and_physical_policy(plan,change):
    raw=read_json(plan);d=raw['definition']
    if change=='checksum':raw['sha256']='0'*64
    elif change=='stage':(plan.parent/'oracle.sqlite').write_bytes(b'not the stage')
    elif change=='path':d['cases'][0]['stage']['path']='../outside.sqlite'
    elif change=='layout':d['cases'][0]['design']['layout']='arbitrary'
    elif change=='indexes':d['cases'][0]['design']['secondary_indexes']={'students':[[['arbitrary',1]]]}
    elif change=='implementation':d['implementation_sha256']['workload_queries.py']='0'*64
    else:d['workload']='arbitrary'
    if change not in {'checksum','stage'}:raw['sha256']=digest(d)
    write_json(plan,raw)
    with pytest.raises(ValueError):read_database_plan(plan)


def test_offline_planning_never_connects_to_mongodb(corpus,tmp_path,monkeypatch):
    import docify.workload_mongo as module
    def forbidden(*args,**kwargs):raise AssertionError('Offline planning connected to MongoDB')
    monkeypatch.setattr(module,'MongoClient',forbidden)
    report=prepare_database_plan(corpus[0],model_paths=[],encoder_path=None,output=tmp_path/'offline')
    assert len(report['cases'])==5 and all(c['status']=='ready' for c in report['cases'])


@pytest.mark.parametrize('uri',['mongodb://example.com:27017','mongodb://127.0.0.1:27018/production','not-a-uri','mongodb://127.0.0.1:27018,example.com:27017/'])
def test_native_uri_guard_fails_before_connection(uri,monkeypatch):
    import docify.workload_mongo as module
    monkeypatch.setenv('DOCIFY_BENCHMARK_URI',uri)
    monkeypatch.setattr(module,'MongoClient',lambda *a,**k:pytest.fail('Unsafe target connected'))
    with pytest.raises(ValueError,match='dedicated loopback'):benchmark_client()


@pytest.mark.parametrize('kwargs',[{}, {'confirm_writes':True,'trials':0},{'confirm_writes':True,'iterations':1001}, {'confirm_writes':True,'warmups':51},{'confirm_writes':True,'batch_size':1001}])
def test_write_acknowledgement_and_measurement_budgets_precede_output(plan,tmp_path,kwargs):
    with pytest.raises(ValueError):benchmark_database(plan,output=tmp_path/'run',**kwargs)
    assert not (tmp_path/'run').exists()


@pytest.fixture(scope='module')
def native_server(tmp_path_factory):
    existing=os.getenv('DOCIFY_TEST_BENCHMARK_URI')
    if existing:
        previous=os.environ.get('DOCIFY_BENCHMARK_URI')
        os.environ['DOCIFY_BENCHMARK_URI']=existing
        client=benchmark_client()
        try:yield existing,client
        finally:
            client.close()
            if previous is None:os.environ.pop('DOCIFY_BENCHMARK_URI',None)
            else:os.environ['DOCIFY_BENCHMARK_URI']=previous
        return
    binary=os.getenv('DOCIFY_TEST_MONGOD')
    if not binary:pytest.skip('Set DOCIFY_TEST_BENCHMARK_URI to a dedicated local server or DOCIFY_TEST_MONGOD to a prepared binary; tests never download or use a production URI')
    directory=tmp_path_factory.mktemp('private-mongod')
    with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    process=subprocess.Popen([binary,'--dbpath',str(directory),'--bind_ip','127.0.0.1','--port',str(port),'--nounixsocket','--wiredTigerCacheSizeGB','0.25','--setParameter','diagnosticDataCollectionEnabled=false','--logpath',str(directory/'server.log')],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    from pymongo import MongoClient
    uri=f'mongodb://127.0.0.1:{port}/?directConnection=true';client=MongoClient(uri,serverSelectionTimeoutMS=100)
    try:
        for _ in range(100):
            if process.poll() is not None:pytest.fail((directory/'server.log').read_text()[-2000:])
            try:client.admin.command('ping');break
            except Exception:time.sleep(.1)
        else:pytest.fail('Private MongoDB startup timed out')
        yield uri,client
    finally:
        client.close();process.terminate();process.wait(timeout=30)


def test_native_all_layouts_full_facts_queries_mutations_and_cleanup(plan,tmp_path,native_server,monkeypatch):
    uri,client=native_server;monkeypatch.setenv('DOCIFY_BENCHMARK_URI',uri)
    report=benchmark_database(plan,output=tmp_path/'run',confirm_writes=True,trials=2,iterations=3,warmups=1)
    assert len(report['trials'])==10 and len(report['cases'])==5
    assert all(c['status']=='passed' for c in report['cases'].values())
    assert read_json(tmp_path/'run/run-state.json')['status']=='complete'
    for trial in report['trials']:
        assert trial['cleanup']=='owned-collections-removed'
        assert all(q['correctness_checks']==4 for q in trial['queries'].values())
        assert trial['write_concern']=={'w':1,'j':True}
    assert not any(n.startswith('docify_bench_v16_') for n in client.list_database_names())
    html=(tmp_path/'run/report.html').read_text();assert 'Identical physical designs' in html and '<script' not in html
    assert (tmp_path/'run/queries.csv').exists()
    with pytest.raises(ValueError,match='new'):benchmark_database(plan,output=tmp_path/'run',confirm_writes=True)


def test_native_namespace_ownership_and_retention(native_server,monkeypatch):
    uri,client=native_server;monkeypatch.setenv('DOCIFY_BENCHMARK_URI',uri)
    unrelated=client['docify_bench_guard_'+uuid.uuid4().hex[:16]];unrelated.sentinel.insert_one({'_id':'keep'})
    owned=OwnedDatabase(client,layout='referenced');db=owned.claim()
    token=owned.token;db['__docify_benchmark_owner'].update_one({'_id':'owner'},{'$set':{'token':'changed'}})
    with pytest.raises(ValueError,match='ownership'):owned.cleanup()
    assert unrelated.sentinel.find_one({'_id':'keep'})
    db['__docify_benchmark_owner'].update_one({'_id':'owner'},{'$set':{'token':token}});owned.cleanup()
    kept=OwnedDatabase(client,layout='referenced',keep=True);kept.claim()
    assert kept.cleanup()=='kept-for-inspection'
    kept.claimed=True;kept.keep=False;kept.cleanup()
    unrelated.drop_collection('sentinel')


def test_native_corrupt_bson_types_are_rejected(stage,tmp_path,native_server):
    from docify.workload_mongo import load_documents,verify_facts
    _,client=native_server;owned=OwnedDatabase(client,layout='referenced');db=owned.claim()
    try:
        with closing(readonly_stage(stage[0])) as connection:load_documents(db,connection,'referenced')
        client[owned.name].command('collMod','enrollments',validationLevel='off')
        db.enrollments.update_one({}, {'$set':{'grade':'70'}})
        with pytest.raises(ValueError,match='types'):verify_facts(db,'referenced',stage[1],tmp_path/'corrupt.sqlite')
    finally:owned.cleanup()


def test_native_size_workload_matrix_runs_end_to_end(tmp_path,native_server,monkeypatch):
    monkeypatch.setenv('DOCIFY_BENCHMARK_URI',native_server[0])
    result=database_suite(output=tmp_path/'matrix',model_paths=[],encoder_path=None,rows=(100,200),workloads=('student-read','write-heavy'),
        trials=1,iterations=1,warmups=0,confirm_writes=True)
    assert len(result['runs'])==4 and all(r['passed_cases']==5 for r in result['runs'])
    assert (tmp_path/'matrix/scale-results.csv').exists()


def test_cli_help_for_practical_commands():
    for command in ('prepare-workload','plan-database','benchmark-database','database-suite'):
        result=subprocess.run([sys.executable,'-m','docify.cli',command,'--help'],text=True,capture_output=True)
        assert result.returncode==0 and '--output' in result.stdout


@pytest.mark.parametrize('kwargs',[{'trials':0},{'iterations':1001},{'margin':float('nan')},{'mapping_policy':'invented'},{'variant':'invented'}])
def test_invalid_matrix_arguments_fail_before_connecting_or_output(tmp_path,monkeypatch,kwargs):
    import docify.workload_mongo as mongo
    monkeypatch.setattr(mongo,'benchmark_client',lambda:pytest.fail('Invalid matrix connected'))
    with pytest.raises(ValueError):database_suite(output=tmp_path/'bad',model_paths=[],encoder_path=None,confirm_writes=True,**kwargs)
    assert not (tmp_path/'bad').exists()


def test_worker_timeout_keeps_failed_state_and_does_not_publish_summary(plan,tmp_path,monkeypatch):
    import docify.workload_runner as runner
    import docify.workload_mongo as mongo
    class Client:
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def server_info(self):return {'version':'7.0.48','gitVersion':'test'}
    monkeypatch.setattr(mongo,'benchmark_client',Client)
    monkeypatch.setattr(runner,'environment',lambda:{'test':'worker-timeout'})
    def timeout(*args,**kwargs):raise subprocess.TimeoutExpired(args[0],1)
    monkeypatch.setattr(runner.subprocess,'run',timeout)
    with pytest.raises(ValueError,match='timed out'):
        benchmark_database(plan,output=tmp_path/'failed',confirm_writes=True,trials=1,iterations=1,warmups=0)
    assert read_json(tmp_path/'failed/run-state.json')['status']=='failed'
    assert not (tmp_path/'failed/summary.json').exists()


def test_different_case_fact_populations_are_rejected_before_writes(plan):
    raw=read_json(plan)
    raw['definition']['cases'][2]['facts']=deepcopy(raw['definition']['cases'][2]['facts'])
    raw['definition']['cases'][2]['facts']['counts']['enrollments']-=1
    raw['sha256']=digest(raw['definition']);write_json(plan,raw)
    with pytest.raises(ValueError,match='complete business facts'):read_database_plan(plan)


@pytest.mark.parametrize('variant',['clean','aliases'])
def test_csv_import_contract_preserves_headers_and_uses_business_field_joins(tmp_path,variant):
    from bson import ObjectId
    from docify.workload_mongo import csv_documents,csv_fields
    from docify.workload_queries import query_pipeline,read_command
    root=tmp_path/'source';prepare_school(output=root,rows=100,variant=variant)
    corpus,_=load_school(root/'manifest.json');fields=csv_fields(corpus)
    report=prepare_database_plan(root/'manifest.json',model_paths=[],encoder_path=None,output=tmp_path/'plan')
    csv_case=next(c for c in report['cases'] if c['name']=='csv-import')
    business_case=next(c for c in report['cases'] if c['name']=='baseline')
    assert csv_case['facts']==business_case['facts']
    assert csv_case['design']['physical_design_sha256']!=business_case['design']['physical_design_sha256']
    assert csv_case['design']['source_fields']==fields and not csv_case['ingestion']['compass_client_measured']
    rows=list(csv_documents(root/'manifest.json',corpus,'courses'))
    assert all(isinstance(r['_id'],ObjectId) and type(r[fields['courses']['credits']]) is int for r in rows)
    assert len({r['_id'] for r in rows})==corpus.config.courses
    assert set(rows[0])=={'_id',*corpus.sources['courses'].headers}
    p=next(canonical_rows(corpus.config,'enrollments'))
    command=read_command('csv-import','student_lookup',p,source_fields=fields)
    assert command['filter']=={fields['students']['student_id']:p['student_id']}
    for query,axis in [('transcript','course'),('roster','student'),('term_summary','course')]:
        _,pipeline=query_pipeline('csv-import',query,p,source_fields=fields)
        lookup=next(stage['$lookup'] for stage in pipeline if '$lookup' in stage)
        assert lookup['foreignField']==fields[axis+'s'][axis+'_id'] and lookup['foreignField']!='_id'


@pytest.mark.parametrize('change',['source_fields','identity','validation','layout','inventory'])
def test_csv_plan_cannot_silently_gain_optimized_identity_or_drop_control(plan,change):
    raw=read_json(plan);definition=raw['definition'];case=next(c for c in definition['cases'] if c['name']=='csv-import')
    if change=='source_fields':case['design']['source_fields']['students']['student_id']='_id'
    elif change=='identity':case['design']['identity_policy']='business-key'
    elif change=='validation':case['design']['schema_validation']='strict'
    elif change=='layout':case['design']['layout']='referenced'
    else:definition['cases'].remove(case)
    raw['sha256']=digest(definition);write_json(plan,raw)
    with pytest.raises(ValueError):read_database_plan(plan)


def test_compass_session_requires_explicit_creation_and_cleanup_confirmation(tmp_path,monkeypatch):
    import docify.workload_compass as module
    monkeypatch.setattr(module,'benchmark_client',lambda:pytest.fail('Unconfirmed command connected'))
    with pytest.raises(ValueError,match='confirm-benchmark-writes'):
        module.prepare_compass_import(tmp_path/'missing.json',output=tmp_path/'session')
    with pytest.raises(ValueError,match='confirm-benchmark-writes'):
        module.cleanup_compass_import(tmp_path/'missing.json')
    assert not (tmp_path/'session').exists()


def populate_manual_import(client,database,manifest,corpus):
    """Independent simulation of user import: CSV DictReader and PyMongo-generated IDs."""
    import csv
    for table in FIELDS:
        with (manifest.parent/(table+'.csv')).open(newline='') as handle:
            rows=list(csv.DictReader(handle))
        integer_fields={'credits','credit_hours','grade','final_grade'}
        for row in rows:
            for field in integer_fields & row.keys():row[field]=int(row[field])
        client[database][table].insert_many(rows)


def test_native_alias_csv_import_all_operations_and_manual_readonly_parity(tmp_path,native_server,monkeypatch):
    from bson import ObjectId
    from pymongo.synchronous.collection import Collection
    from docify.workload_compass import prepare_compass_import,check_compass_import,cleanup_compass_import
    from docify.workload_queries import execute_read,mutate,enrollment_value
    uri,client=native_server;monkeypatch.setenv('DOCIFY_BENCHMARK_URI',uri)
    root=tmp_path/'source';prepare_school(output=root,rows=100,variant='aliases',distribution='skewed')
    manifest=root/'manifest.json';corpus,_=load_school(manifest)
    imported=prepare_compass_import(manifest,output=tmp_path/'session',confirm_writes=True)
    db=client[imported['database']]
    try:
        populate_manual_import(client,db.name,manifest,corpus)
        assert all(isinstance(r['_id'],ObjectId) for r in db.enrollments.find({}))
        with monkeypatch.context() as patch:
            def forbidden(*args,**kwargs):pytest.fail('Read-only Compass parity check attempted a document/index write')
            for name in ('insert_one','insert_many','update_one','update_many','replace_one','delete_one','delete_many','drop','create_index'):
                patch.setattr(Collection,name,forbidden)
            checked=check_compass_import(tmp_path/'session/session.json',output=tmp_path/'check',compass_version='test-simulation',type_notes='Explicit integer types')
        assert checked['status']=='passed' and checked['structure']['secondary_indexes']==0
        assert checked['facts']['counts']['enrollments']==100
        assert len(checked['read_checks'])==4
        fields=checked['source_fields']
        with closing(readonly_stage(tmp_path/'session/plan/oracle.sqlite')) as connection:
            for query in ('grade_update','enrollment_insert'):
                p=parameters(connection,corpus.config,query,0)
                result=mutate(db,'csv-import',query,p,source_fields=fields)
                assert result.acknowledged
                key=p['enrollment_id'] if query=='grade_update' else p['inserted_id']
                value=enrollment_value(db,'csv-import',p,key,source_fields=fields)
                expected={f:p[f] for f in FIELDS['enrollments']}
                if query=='grade_update':expected['grade']=p['new_grade']
                else:expected['enrollment_id']=p['inserted_id']
                assert value==expected
                mutate(db,'csv-import',query,p,undo=True,source_fields=fields)
                restored=enrollment_value(db,'csv-import',p,key,source_fields=fields)
                assert restored==({f:p[f] for f in FIELDS['enrollments']} if query=='grade_update' else None)
    finally:
        cleanup_compass_import(tmp_path/'session/session.json',confirm_writes=True)
    assert db.name not in client.list_database_names()


@pytest.mark.parametrize('change',['index','type','identity','extra-field','duplicate','missing-parent','validator'])
def test_native_manual_import_must_match_complete_plain_csv_contract(tmp_path,native_server,monkeypatch,change):
    from docify.workload_compass import prepare_compass_import,check_compass_import,cleanup_compass_import
    uri,client=native_server;monkeypatch.setenv('DOCIFY_BENCHMARK_URI',uri)
    root=tmp_path/'source';prepare_school(output=root,rows=100)
    manifest=root/'manifest.json';corpus,_=load_school(manifest)
    imported=prepare_compass_import(manifest,output=tmp_path/'session',confirm_writes=True)
    db=client[imported['database']]
    try:
        populate_manual_import(client,db.name,manifest,corpus)
        if change=='index':db.students.create_index('student_id')
        elif change=='type':db.enrollments.update_one({}, {'$set':{'grade':'70'}})
        elif change=='identity':
            row=db.students.find_one({});db.students.delete_one({'_id':row['_id']});row['_id']=row['student_id'];db.students.insert_one(row)
        elif change=='extra-field':db.students.update_one({}, {'$set':{'extra':True}})
        elif change=='duplicate':
            row=db.students.find_one({});row.pop('_id');db.students.insert_one(row)
        elif change=='missing-parent':db.students.delete_one({})
        else:db.command('collMod','students',validator={'student_id':{'$type':'string'}})
        with pytest.raises(ValueError):check_compass_import(tmp_path/'session/session.json',output=tmp_path/'check')
        assert read_json(tmp_path/'check/run-state.json')['status']=='failed'
        assert not (tmp_path/'check/summary.json').exists()
    finally:cleanup_compass_import(tmp_path/'session/session.json',confirm_writes=True)


def test_native_csv_baseline_comparison_reports_and_size_progress(plan,tmp_path,native_server,monkeypatch,capsys):
    import csv
    monkeypatch.setenv('DOCIFY_BENCHMARK_URI',native_server[0])
    report=benchmark_database(plan,output=tmp_path/'run',confirm_writes=True,trials=1,iterations=2,warmups=1)
    csv_case=report['cases']['csv-import']
    csv_trial=next(t for t in report['trials'] if t['case']=='csv-import')
    assert csv_trial['indexes']['budget']==0 and not csv_trial['indexes']['secondary_indexes']
    assert csv_case['weighted_improvement_vs_csv_percent']==0
    assert csv_case['relative_to_csv_import']==dict.fromkeys(csv_case['queries'],0.)
    assert all(c['facts']==csv_case['facts'] for c in report['cases'].values())
    assert csv_case['design']['physical_design_sha256']!=report['cases']['baseline']['design']['physical_design_sha256']
    assert all(len(c['queries'])==6 for c in report['cases'].values())
    assert '100 enrollment rows; student-read' in capsys.readouterr().err
    records=list(csv.DictReader((tmp_path/'run/queries.csv').open()))
    assert len(records)==30 and 'median_latency_improvement_vs_csv_percent' in records[0]
    html=(tmp_path/'run/report.html').read_text()
    assert 'Weighted improvement vs CSV' in html and 'not measured Compass importer speed' in html


def test_compass_cli_commands_explain_manual_parity_and_owned_cleanup():
    for command in ('prepare-compass-import','check-compass-import','cleanup-compass-import'):
        result=subprocess.run([sys.executable,'-m','docify.cli',command,'--help'],text=True,capture_output=True)
        assert result.returncode==0 and ('--session' in result.stdout or '--manifest' in result.stdout)
