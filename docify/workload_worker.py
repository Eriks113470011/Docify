"""One isolated practical database trial; only generated owned namespaces are writable."""
from __future__ import annotations

import argparse
from contextlib import closing
from pathlib import Path
import threading
import time

from .benchmark_support import RssSampler, distribution, file_sha, read_json, write_json


class ServerProbe:
    def __init__(self,client):
        self.client=client;self.samples=[];self.stop=threading.Event();self.process=None;self.cpu_start=None;self.io_start=None;self.unavailable=None;self.cache_maximum=None;self.engine=None
        try:
            import psutil
            from pymongo import timeout
            with timeout(2):status=client.admin.command('serverStatus')
            process=psutil.Process(status['pid'])
            if process.name()=='mongod':
                self.process=process;self.cpu_start=process.cpu_times();self.io_start=process.io_counters()
        except Exception:
            pass
        self.sample();self.thread=threading.Thread(target=self.run,daemon=True);self.thread.start()

    def sample(self):
        try:
            from pymongo import timeout
            with timeout(2):status=self.client.admin.command('serverStatus')
            rss=status.get('mem',{}).get('resident')
            if rss is not None:self.samples.append(int(rss)*2**20)
            else:self.unavailable='Server RSS field unavailable'
            self.cache_maximum=status.get('wiredTiger',{}).get('cache',{}).get('maximum bytes configured')
            self.engine=status.get('storageEngine',{}).get('name')
        except Exception as error:self.unavailable=type(error).__name__

    def run(self):
        while not self.stop.wait(.5):self.sample()

    def finish(self):
        self.stop.set();self.thread.join(timeout=6);self.sample();cpu=io=None
        if self.process is not None:
            try:
                end=self.process.cpu_times();end_io=self.process.io_counters()
                cpu=(end.user-self.cpu_start.user)+(end.system-self.cpu_start.system)
                io={k:getattr(end_io,k)-getattr(self.io_start,k) for k in ('read_count','write_count','read_bytes','write_bytes')}
            except Exception:pass
        return {'sampled_server_peak_rss_bytes':max(self.samples) if self.samples else None,'resident_samples':len(self.samples),
            'sampling_interval_seconds':.5,'verified_native_server_cpu_seconds':cpu,'verified_native_server_io_delta':io,
            'wiredtiger_cache_maximum_bytes':self.cache_maximum,'storage_engine':self.engine,
            'unavailable_reason':self.unavailable,
            'scope':'Whole mongod during loading, verification and workload; includes native/cache memory, not per-query allocations. Polling may miss peaks. CPU/I/O require a verified same-host mongod process and may be unavailable with Docker. Other clients are not excluded by these counters.'}


def summarize_explain(value):
    def stats(v):return {k:v.get(k) for k in ('nReturned','executionTimeMillis','totalDocsExamined','totalKeysExamined','executionSuccess')}
    result={'cursor':stats(value['executionStats']) if 'executionStats' in value else None,'lookups':[],'stages':[]}
    for stage in value.get('stages',[]):
        result['stages'] += [k for k in stage if k.startswith('$')]
        if '$cursor' in stage:result['cursor']=stats(stage['$cursor'].get('executionStats',{}))
        if '$lookup' in stage:result['lookups'].append({k:stage.get(k) for k in ('totalDocsExamined','totalKeysExamined','collectionScans','indexesUsed','nReturned')})
    return result


def run_trial(request):
    from pymongo import timeout
    from .matching_model import digest
    from .workload_data import FIELDS, School, fact_digest, load_school
    from .workload_design import CSV_LAYOUT, QUERY_NAMES, WORKLOADS, choose_design, describe_stage
    from .workload_mongo import (OwnedDatabase, benchmark_client, create_indexes, load_documents, readonly_stage, storage_stats, verify_facts, verify_csv_structure)
    from .workload_plan import read_database_plan
    from .workload_queries import enrollment_value, execute_read, mutate, oracle, parameters, read_command

    definition,sha=read_database_plan(Path(request['plan']),check_sources=False)
    if sha!=request['plan_sha256']:raise ValueError('Worker plan identity changed')
    case=next((c for c in definition['cases'] if c['name']==request['case']),None)
    if not case or case['status']!='ready':raise ValueError('Worker case is not runnable')
    iterations,warmups,timeout_ms=(request[k] for k in ('iterations','warmups','timeout_ms'))
    if any(type(v) is not int for v in (iterations,warmups,timeout_ms)) or not 1<=iterations<=1000 or not 0<=warmups<=50 or not 100<=timeout_ms<=120_000:
        raise ValueError('Invalid database worker measurement budget')
    if type(request['keep_databases']) is not bool or type(request['batch_size']) is not int or not 1<=request['batch_size']<=1000:
        raise ValueError('Invalid retention or batch setting')
    config=School.model_validate(definition['corpus']['config'])
    layout=case['design']['layout'];stage=Path(request['plan']).parent/case['stage']['path']
    source_fields=case['design'].get('source_fields')
    corpus=load_school(Path(definition['manifest']))[0] if layout==CSV_LAYOUT else None
    client=benchmark_client();owned=OwnedDatabase(client,layout=layout,keep=request['keep_databases'])
    write_json(Path(request['folder'])/'namespace.json',{'database':owned.name,'owner_token':owned.token,
        'case':case['name'],'trial':request['trial'],'plan_sha256':sha,'status':'allocated-before-claim; inspect response or database ownership before cleanup'})
    probe=ServerProbe(client);probe_report=None;started=time.perf_counter()
    try:
        server=client.server_info()
        if tuple(int(x) for x in server['version'].split('.')[:2])<(7,0):raise ValueError('Practical benchmark requires MongoDB 7.0 or newer')
        with closing(readonly_stage(stage)) as connection:
            if fact_digest(connection)!=case['facts']:raise ValueError('Staged logical facts differ before database writes')
            actual_profile=describe_stage(connection,max_children=case['design']['profile']['max_children_policy'])
            if actual_profile!=case['design']['profile']:raise ValueError('Frozen cardinality/document profile differs from staged data')
            if case['arm']=='model-pipeline' and choose_design(actual_profile,definition['workload'])['physical_design_sha256']!=case['design']['physical_design_sha256']:
                raise ValueError('Model pipeline design differs from the shared selection policy')
            before=time.perf_counter();db=owned.claim();create_seconds=time.perf_counter()-before
            load=load_documents(db,connection,layout,batch_size=request['batch_size'],manifest=Path(definition['manifest']),corpus=corpus)
            indexes=create_indexes(db,layout,case['design']['indexes'])
            if layout==CSV_LAYOUT:verify_csv_structure(db)
            before=time.perf_counter();verify_facts(db,layout,case['facts'],Path(request['folder'])/'verify-before.sqlite',source_fields=source_fields)
            before_verification=time.perf_counter()-before
            results={}
            for query in QUERY_NAMES:
                times=[];cpu_times=[];checks=[];params=[]
                for index in range(warmups+iterations):
                    p=parameters(connection,config,query,index);params.append(p)
                    expected=oracle(connection,query,p) if query not in {'grade_update','enrollment_insert'} else None
                    before=time.perf_counter();cpu=time.process_time()
                    if expected is not None:
                        with timeout(timeout_ms/1000):actual=execute_read(db,layout,query,p,timeout_ms=timeout_ms,source_fields=source_fields)
                        seconds=time.perf_counter()-before;cpu_seconds=time.process_time()-cpu
                        if actual!=expected:raise ValueError('Logical query result differs from independent SQL oracle: '+query)
                        checks.append(digest(actual))
                    else:
                        touched=False
                        try:
                            touched=True
                            with timeout(timeout_ms/1000):result=mutate(db,layout,query,p,source_fields=source_fields)
                            seconds=time.perf_counter()-before;cpu_seconds=time.process_time()-cpu
                            if not result.acknowledged:raise ValueError('Write acknowledgement unavailable')
                            key=p['enrollment_id'] if query=='grade_update' else p['inserted_id']
                            actual=enrollment_value(db,layout,p,key,source_fields=source_fields)
                            expected={field:p[field] for field in FIELDS['enrollments']}
                            if query=='grade_update':expected['grade']=p['new_grade']
                            else:expected['enrollment_id']=p['inserted_id']
                            if actual!=expected:raise ValueError('Mutation state differs from canonical expectation')
                            checks.append(digest(actual))
                        finally:
                            if touched:
                                with timeout(timeout_ms/1000):mutate(db,layout,query,p,undo=True,source_fields=source_fields)
                                restored=enrollment_value(db,layout,p,p['enrollment_id'] if query=='grade_update' else p['inserted_id'],source_fields=source_fields)
                                original={field:p[field] for field in FIELDS['enrollments']} if query=='grade_update' else None
                                if restored!=original:raise ValueError('Mutation restoration failed; trial invalid')
                    if index>=warmups:times.append(seconds);cpu_times.append(cpu_seconds)
                results[query]={'latency_seconds':distribution(times),'client_cpu_seconds':distribution(cpu_times),
                    'serial_operations_per_second':len(times)/sum(times),'correctness_checks':len(checks),'results_sha256':digest(checks),
                    'parameters_sha256':digest(params),'explain':None}
                if query not in {'grade_update','enrollment_insert'}:
                    try:
                        p=params[0]
                        command=read_command(layout,query,p,source_fields=source_fields)
                        value=db.command('explain',command,verbosity='executionStats',maxTimeMS=timeout_ms)
                        results[query]['explain']=summarize_explain(value)
                    except Exception as error:results[query]['explain_unavailable']=type(error).__name__
            before=time.perf_counter();verify_facts(db,layout,case['facts'],Path(request['folder'])/'verify-after.sqlite',source_fields=source_fields)
            if layout==CSV_LAYOUT:verify_csv_structure(db)
            after_verification=time.perf_counter()-before
            storage=storage_stats(db,layout)
            weights=WORKLOADS[definition['workload']]
            weighted=sum(weights[q]*results[q]['latency_seconds']['mean'] for q in QUERY_NAMES)/sum(weights.values())
            report={'format':'docify.database-trial','format_version':1,'plan_sha256':sha,'case':case['name'],
                'trial':request['trial'],'physical_design_sha256':case['design']['physical_design_sha256'],'layout':layout,'index_policy':case['design']['indexes'],
                'database':owned.name,'ingestion':case.get('ingestion'),'server':{k:server.get(k) for k in ('version','gitVersion','storageEngines')},
                'write_concern':{'w':1,'j':True},'collection_creation_seconds':create_seconds,'load':load,'indexes':indexes,
                'verification_seconds':{'before_queries':before_verification,'after_restoration':after_verification},'facts':case['facts'],
                'queries':results,'weighted_mean_operation_seconds':weighted,'storage':storage,
                'iterations_per_query':iterations,'warmups_per_query':warmups,'body_seconds':time.perf_counter()-started,
                'measurement_scope':'Single-client normal operations; result cursors fully consumed. Correctness checks, rollback and explain are outside operation timings. Data is loaded and verified before warmups; no cold-cache claim. Weighted mean is a declared workload estimate, not measured concurrent throughput.'}
            if file_sha(stage)!=case['stage']['sha256']:raise ValueError('Canonical staging file changed during trial')
            probe_report=probe.finish();probe=None
            report['server_resources']=probe_report
            report['cleanup']=owned.cleanup()
            return report
    finally:
        if probe is not None:probe.finish()
        if owned.claimed:owned.cleanup()
        client.close()


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--request',type=Path,required=True);parser.add_argument('--response',type=Path,required=True)
    args=parser.parse_args();sampler=None
    try:
        sampler=RssSampler();request=read_json(args.request);result=run_trial(request)
        result['client_memory']=sampler.finish();sampler=None;write_json(args.response,result)
    except Exception as error:
        if sampler is not None:
            try:sampler.finish()
            except Exception:pass
        # URI credentials are never written to requests, reports, or exception logs.
        message=str(error) if isinstance(error,ValueError) else f'{type(error).__name__} code={getattr(error,"code",None)}'
        parser.exit(2,'Docify database benchmark: '+message+'\n')


if __name__=='__main__':main()
