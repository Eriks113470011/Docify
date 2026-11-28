"""Optional manual Compass import parity checks in leased disposable namespaces.

This does not drive Compass, time its importer, or claim that user imports were
performed by a particular client. Automated performance runs use fresh CSV arms.
"""
from __future__ import annotations

from contextlib import closing
from pathlib import Path
import re

from .benchmark_support import read_json, write_json
from .matching_model import digest
from .workload_data import FIELDS, School
from .workload_design import CSV_LAYOUT, QUERY_NAMES
from .workload_mongo import OWNER, PREFIX, OwnedDatabase, benchmark_client, collections, readonly_stage, verify_csv_structure, verify_facts
from .workload_plan import prepare_database_plan, read_database_plan
from .workload_queries import execute_read, oracle, parameters


def prepare_compass_import(manifest, *, output, confirm_writes=False):
    if not confirm_writes: raise ValueError('Use --confirm-benchmark-writes to create empty disposable import collections')
    if output.exists(): raise ValueError('Choose a new Compass import session directory')
    # Fully audit sources before connecting or claiming a namespace.
    definition=prepare_database_plan(manifest,model_paths=[],encoder_path=None,output=output/'plan')
    case=next(c for c in definition['cases'] if c['name']=='csv-import')
    write_json(output/'run-state.json',{'status':'preparing'})
    owned=None
    try:
        with benchmark_client() as client:
            owned=OwnedDatabase(client,layout=CSV_LAYOUT)
            server=client.server_info()
            session={'format':'docify.compass-import-session','format_version':1,'database':owned.name,'owner_token':owned.token,
                'plan':'plan/plan.json','server':{k:server[k] for k in ('version','gitVersion')}}
            # Lease is available even if collection creation is interrupted.
            write_json(output/'session.json',{'definition':session,'sha256':digest(session)})
            owned.claim()
            contracts={table:{source:('Int32' if canonical in {'grade','credits'} else 'String')
                for canonical,source in fields.items()} for table,fields in case['design']['source_fields'].items()}
            instructions={'database':owned.name,'field_types':contracts,
                'csv_files':{table:str((manifest.parent/source['path']).resolve()) for table,source in definition['corpus']['sources'].items()},
                'notes':['Connect Compass to the dedicated benchmark server, normally localhost:27018. Do not change the ownership collection.',
                    'Import each listed CSV into its matching empty collection using Add Data > Import JSON or CSV file. Import every field once.',
                    'Leave headers unchanged, retain generated ObjectIds and add no indexes or validation. Select the declared field types.',
                    'If inferred/default types differ, record that observation before adjusting them. This is an explicit typed import, not an assumption about Compass defaults.',
                    'Run check-compass-import after all three imports. It performs database reads only; no timed performance results or write operations are produced.']}
            write_json(output/'import-instructions.json',instructions)
            lines=['# Manual Compass import check','',f"Database: `{owned.name}`",'',*instructions['notes'],'']
            for table,types in contracts.items():
                lines += [f'## {table}', '', instructions['csv_files'][table], '', '| CSV field | BSON type |','| --- | --- |',
                    *[f'| {field} | {kind} |' for field,kind in types.items()], '']
            (output/'IMPORT.md').write_text('\n'.join(lines),encoding='utf-8')
            write_json(output/'run-state.json',{'status':'awaiting-manual-import','database':owned.name})
            return instructions
    except BaseException as error:
        write_json(output/'run-state.json',{'status':'failed','error_type':type(error).__name__,
            'note':'Inspect session.json for an allocated namespace. Cleanup checks ownership and enumerated collections.'})
        raise


def read_session(path):
    raw=read_json(path)
    if not isinstance(raw,dict) or set(raw)!={'definition','sha256'}:raise ValueError('Invalid Compass import session')
    value=raw['definition']
    if not isinstance(value,dict) or raw['sha256']!=digest(value):raise ValueError('Compass import session checksum mismatch')
    if (set(value)!={'format','format_version','database','owner_token','plan','server'} or
        value['format']!='docify.compass-import-session' or type(value['format_version']) is not int or value['format_version']!=1 or
        value['plan']!='plan/plan.json' or not isinstance(value['owner_token'],str) or not re.fullmatch('[a-f0-9]{32}',value['owner_token']) or
        value['database']!=PREFIX+value['owner_token'][:16]):
        raise ValueError('Invalid owned Compass import namespace')
    return value


def leased_database(client, session):
    server=client.server_info()
    if {k:server[k] for k in ('version','gitVersion')}!=session['server']:raise ValueError('Compass session MongoDB version changed')
    db=client[session['database']]
    # Checking ownership never creates a missing database/collection.
    owner=db[OWNER].find_one({'_id':'owner'})
    if not owner or owner.get('token')!=session['owner_token']:raise ValueError('Compass import ownership missing or changed')
    if set(db.list_collection_names())!={OWNER,*collections(CSV_LAYOUT)}:raise ValueError('Compass import collection inventory changed')
    return db


def check_compass_import(session_path, *, output, compass_version=None, type_notes=None):
    if output.exists():raise ValueError('Choose a new Compass check output directory')
    session=read_session(session_path)
    definition,_=read_database_plan(session_path.parent/session['plan'])
    case=next(c for c in definition['cases'] if c['name']=='csv-import')
    fields=case['design']['source_fields'];config=School.model_validate(definition['corpus']['config'])
    output.mkdir(parents=True,mode=0o700)
    write_json(output/'run-state.json',{'status':'checking'})
    try:
        with benchmark_client() as client:
            db=leased_database(client,session);structure=verify_csv_structure(db)
            facts=verify_facts(db,CSV_LAYOUT,case['facts'],output/'verify.sqlite',source_fields=fields)
            checks={}
            with closing(readonly_stage(session_path.parent/'plan'/case['stage']['path'])) as connection:
                for query in QUERY_NAMES[:4]:
                    values=[]
                    for i in range(3):
                        p=parameters(connection,config,query,i)
                        actual=execute_read(db,CSV_LAYOUT,query,p,timeout_ms=30_000,source_fields=fields)
                        if actual!=oracle(connection,query,p):raise ValueError('Manual import query results differ: '+query)
                        values.append(digest(actual))
                    checks[query]={'checked_parameters':3,'results_sha256':digest(values)}
            # Recheck ownership/structure after reads; no writes or timing samples.
            leased_database(client,session);verify_csv_structure(db)
        if read_database_plan(session_path.parent/session['plan'])[1]!=digest(definition):raise ValueError('Compass check plan changed')
        result={'format':'docify.compass-import-check','status':'passed','database':session['database'],
            'facts':facts,'structure':structure,'read_checks':checks,'source_fields':fields,
            'compass_version_user_reported':compass_version,'type_notes_user_reported':type_notes,
            'scope':'Read-only stored-data/structure/query parity check of a user-populated namespace. Client provenance and GUI import time are not independently measured. Use database-suite for fresh automated trials.'}
        write_json(output/'summary.json',result);write_json(output/'run-state.json',{'status':'complete'})
        return result
    except BaseException as error:
        write_json(output/'run-state.json',{'status':'failed','error_type':type(error).__name__})
        raise


def cleanup_compass_import(session_path, *, confirm_writes=False):
    if not confirm_writes:raise ValueError('Use --confirm-benchmark-writes to remove only the leased generated import collections')
    session=read_session(session_path)
    with benchmark_client() as client:
        leased_database(client,session)
        owned=OwnedDatabase(client,layout=CSV_LAYOUT)
        owned.name=session['database'];owned.token=session['owner_token']
        owned.db=client[owned.name];owned.claimed=True
        return {'database':owned.name,'cleanup':owned.cleanup()}
