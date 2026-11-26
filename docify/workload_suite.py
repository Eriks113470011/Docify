"""One command for reproducible size/workload matrices and five-model comparisons."""
from __future__ import annotations

import csv
import io
from pathlib import Path

from .benchmark_support import csv_text,write_json
from .workload_data import School, prepare_school
from .workload_design import WORKLOADS
from .workload_plan import prepare_database_plan
from .workload_runner import benchmark_database,validate_settings


def database_suite(*,output,model_paths,encoder_path,rows=(1000,),workloads=('student-read',),seed=42,variant='clean',distribution='uniform',
                   mapping_policy='strict',margin=0.,max_children=10_000,trials=5,iterations=100,warmups=10,
                   confirm_writes=False,keep_databases=False,timeout_ms=30_000,worker_timeout=1800,batch_size=500):
    if not confirm_writes:raise ValueError('Use --confirm-benchmark-writes for generated benchmark databases')
    if output.exists():raise ValueError('Choose a new practical benchmark suite directory')
    if not 1<=len(rows)<=4 or len(set(rows))!=len(rows) or any(type(n) is not int or not 100<=n<=1_000_000 for n in rows):raise ValueError('Use one to four distinct sizes between 100 and 1,000,000 enrollments')
    if not workloads or len(set(workloads))!=len(workloads) or any(w not in WORKLOADS for w in workloads):raise ValueError('Choose unique supported workloads')
    validate_settings(trials=trials,iterations=iterations,warmups=warmups,timeout_ms=timeout_ms,worker_timeout=worker_timeout,
        batch_size=batch_size,keep_databases=keep_databases,order_seed=seed)
    School(enrollments=rows[0],seed=seed,variant=variant,distribution=distribution)
    if mapping_policy not in {'strict','oracle-assisted'} or type(margin) not in (int,float) or not 0<=margin<=.5 or type(max_children) is not int or not 1<=max_children<=50_000:raise ValueError('Invalid mapping/planning policy')
    if model_paths:
        from .benchmark_protocol import model_inventory
        from .workload_mapping import FIVE_MODELS
        models,inventory=model_inventory(model_paths)
        if any(m['kind'] not in FIVE_MODELS for m in inventory):raise ValueError('Use the five supported practical model kinds')
        if any(m.format=='docify.semantic-pair-matcher' for m in models):
            if encoder_path is None:raise ValueError('Semantic practical plans require --encoder')
            from .semantic_encoder import verify_encoder
            verify_encoder(encoder_path)
    # Availability and model/corpus arguments are validated by the constituent commands.
    from .workload_mongo import benchmark_client
    with benchmark_client():pass
    output.parent.mkdir(parents=True,exist_ok=True);output.mkdir(mode=0o700)
    write_json(output/'run-state.json',{'status':'running'})
    collected=[];runs=[]
    try:
        for size in rows:
            source=output/f'corpus-{size}'
            prepare_school(output=source,rows=size,seed=seed,variant=variant,distribution=distribution)
            for workload in workloads:
                plan=output/f'plan-{size}-{workload}';run=output/f'run-{size}-{workload}'
                prepare_database_plan(source/'manifest.json',model_paths=model_paths,encoder_path=encoder_path,output=plan,
                    workload=workload,mapping_policy=mapping_policy,margin=margin,max_children=max_children)
                report=benchmark_database(plan/'plan.json',output=run,confirm_writes=True,trials=trials,iterations=iterations,warmups=warmups,
                    timeout_ms=timeout_ms,worker_timeout=worker_timeout,batch_size=batch_size,keep_databases=keep_databases,order_seed=seed)
                parsed=list(csv.DictReader(io.StringIO((run/'results.csv').read_text())))
                collected += [{'enrollments':size,'workload':workload,**r} for r in parsed]
                runs.append({'enrollments':size,'workload':workload,'run':run.name,'models':len(report['models']),
                    'passed_cases':sum(c['status']=='passed' for c in report['cases'].values()),'blocked_cases':sum(c['status']=='blocked' for c in report['cases'].values())})
                write_json(output/'progress.json',{'runs':runs})
        (output/'scale-results.csv').write_text(csv_text(collected,list(collected[0])),encoding='utf-8')
        result={'format':'docify.database-suite','format_version':1,'runs':runs,'notes':['Each run has a full report.html, summary.json, results.csv and queries.csv. Source scale families are not independent research splits.','No model name selects a physical layout; identical-design groups are explicit in each report.']}
        write_json(output/'summary.json',result);write_json(output/'run-state.json',{'status':'complete'})
        return result
    except BaseException as error:
        write_json(output/'run-state.json',{'status':'failed','completed_runs':runs,'error_type':type(error).__name__,'message':str(error)})
        raise
