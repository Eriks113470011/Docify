"""Sequential isolated MongoDB trials from a sealed offline plan."""
from __future__ import annotations

import os
from pathlib import Path
import random
import subprocess
import sys
import time

from . import __version__
from .benchmark_support import environment, file_sha, read_json, write_json
from .matching_model import digest
from .workload_plan import read_database_plan
from .workload_reports import aggregate_trials, reports


def validate_settings(*,trials,iterations,warmups,timeout_ms,worker_timeout,batch_size,keep_databases,order_seed):
    for value,low,high,name in [(trials,1,10,'trials'),(iterations,1,1000,'iterations'),(warmups,0,50,'warmups'),
        (timeout_ms,100,120_000,'operation timeout'),(worker_timeout,10,7200,'worker timeout'),(batch_size,1,1000,'batch size'),(order_seed,0,2**31-1,'order seed')]:
        if type(value) is not int or not low<=value<=high:raise ValueError('Invalid '+name)
    if type(keep_databases) is not bool:raise ValueError('Invalid database retention setting')


def benchmark_database(plan, *, output, confirm_writes=False, trials=5, iterations=100, warmups=10, timeout_ms=30_000,
                       worker_timeout=1800, batch_size=500, keep_databases=False, order_seed=42):
    if not confirm_writes:raise ValueError('Use --confirm-benchmark-writes to create isolated generated benchmark collections')
    if output.exists():raise ValueError('Choose a new database benchmark output directory')
    validate_settings(trials=trials,iterations=iterations,warmups=warmups,timeout_ms=timeout_ms,worker_timeout=worker_timeout,
        batch_size=batch_size,keep_databases=keep_databases,order_seed=order_seed)
    definition,sha=read_database_plan(plan)
    # Check availability before creating output or spawning workers. Never read MONGODB_URI/.env.
    from .workload_mongo import benchmark_client
    with benchmark_client() as client:
        server=client.server_info()
    host=environment();output.parent.mkdir(parents=True,exist_ok=True);output.mkdir(mode=0o700)
    workers=output/'workers';workers.mkdir()
    schedule=[(number,c['name']) for number in range(1,trials+1) for c in definition['cases'] if c['status']=='ready']
    rng=random.Random(order_seed);rng.shuffle(schedule)
    settings={'trials':trials,'iterations':iterations,'warmups':warmups,'timeout_ms':timeout_ms,'worker_timeout':worker_timeout,
        'batch_size':batch_size,'keep_databases':keep_databases,'order_seed':order_seed,'schedule':schedule}
    write_json(output/'settings.json',settings);write_json(output/'run-state.json',{'status':'running','plan_sha256':sha})
    measurements=[];started=time.perf_counter();expected_checks={}
    cache_configuration=None
    try:
        for number,name in schedule:
            label=f'{name}-trial-{number:02d}';folder=workers/label;folder.mkdir()
            request={'plan':str(plan.resolve()),'plan_sha256':sha,'case':name,'trial':number,'folder':str(folder.resolve()),
                'iterations':iterations,'warmups':warmups,'timeout_ms':timeout_ms,'batch_size':batch_size,'keep_databases':keep_databases}
            write_json(folder/'request.json',request)
            command=[sys.executable,'-m','docify.workload_worker','--request',str((folder/'request.json').resolve()),'--response',str((folder/'response.json').resolve())]
            print(f"Database benchmark: {definition['corpus']['config']['enrollments']:,} enrollment rows; {definition['workload']}; {label}; {iterations} measured operations per query",file=sys.stderr,flush=True)
            before=time.perf_counter()
            with (folder/'worker.log').open('w',encoding='utf-8') as log:
                try:result=subprocess.run(command,stdout=log,stderr=subprocess.STDOUT,timeout=worker_timeout,
                    env={**os.environ,'ORT_DISABLE_TELEMETRY':'1','OMP_NUM_THREADS':'1','OPENBLAS_NUM_THREADS':'1','MKL_NUM_THREADS':'1'})
                except subprocess.TimeoutExpired as error:
                    raise ValueError(f'Worker timed out: {label}. Inspect its log; generated database cleanup may require inspection.') from error
            if result.returncode:raise ValueError(f'Database trial failed: {label}; inspect {folder / "worker.log"}')
            response=read_json(folder/'response.json')
            if response.get('format')!='docify.database-trial' or response.get('plan_sha256')!=sha or response.get('case')!=name or response.get('trial')!=number:
                raise ValueError('Worker experiment identity differs from the frozen plan')
            if response['server']['version']!=server['version'] or response['server']['gitVersion']!=server['gitVersion']:raise ValueError('MongoDB version changed during benchmark')
            observed=response['server_resources']['wiredtiger_cache_maximum_bytes']
            if cache_configuration is not None and observed is not None and cache_configuration!=observed:raise ValueError('MongoDB cache configuration changed during benchmark')
            if observed is not None:cache_configuration=observed
            case=next(c for c in definition['cases'] if c['name']==name)
            if response['facts']!=case['facts'] or response['physical_design_sha256']!=case['design']['physical_design_sha256']:raise ValueError('Worker data or design identity changed')
            for query,q in response['queries'].items():
                identity=(q['parameters_sha256'],q['results_sha256'])
                if query in expected_checks and expected_checks[query]!=identity:raise ValueError('Compared pipelines executed different parameters or returned different business results')
                expected_checks[query]=identity
                if len(q['latency_seconds']['samples'])!=iterations or q['correctness_checks']!=iterations+warmups:raise ValueError('Worker measurement count differs')
            response['worker_wall_seconds']=time.perf_counter()-before
            measurements.append(response)
            write_json(output/'progress.json',{'completed':len(measurements),'total':len(schedule),'last':label})
        if read_database_plan(plan)[1]!=sha:raise ValueError('Practical plan changed during database measurements')
        summary={'format':'docify.database-benchmark','format_version':1,'docify_version':__version__,'plan_sha256':sha,
            'corpus':definition['corpus'],'models':definition['models'],'workload':definition['workload'],'mapping_policy':definition['mapping_policy'],
            'settings':settings,'environment':host,'server':{k:server.get(k) for k in ('version','gitVersion','storageEngines')},
            'cases':aggregate_trials(definition,measurements),'trials':measurements,'total_seconds':time.perf_counter()-started,
            'implementation_sha256':definition['implementation_sha256'],'notes':list(definition['notes'])}
        for name,value in reports(summary).items():
            if name.endswith('.json'):write_json(output/name,value)
            else:(output/name).write_text(value,encoding='utf-8')
        state='complete-with-blocked-pipelines' if any(c['status']=='blocked' for c in definition['cases']) else 'complete'
        write_json(output/'run-state.json',{'status':state,'plan_sha256':sha,'summary_sha256':file_sha(output/'summary.json')})
        return summary
    except BaseException as error:
        write_json(output/'run-state.json',{'status':'failed','plan_sha256':sha,'completed_trials':len(measurements),
            'error_type':type(error).__name__,'message':str(error),'note':'An interrupted worker may leave only its generated docify_bench_v16_* database; inspect logs before cleanup. No unrelated namespace is a cleanup target.'})
        raise
