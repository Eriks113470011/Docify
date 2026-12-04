"""Auditable design groups and performance reports, with correctness-gated comparisons."""
from __future__ import annotations

import html
import math

from .benchmark_analysis import percentile, table_html
from .benchmark_support import csv_text, distribution
from .workload_design import QUERY_NAMES, WORKLOADS


def aggregate_trials(definition,trials):
    result={}
    for case in definition['cases']:
        measured=[r for r in trials if r['case']==case['name']]
        if not measured:
            result[case['name']]={**case,'trials':0};continue
        queries={}
        for query in QUERY_NAMES:
            values=[v for r in measured for v in r['queries'][query]['latency_seconds']['samples']]
            queries[query]={**distribution(values),'p95':percentile(values,.95),
                'serial_operations_per_second':len(values)/sum(values),'parameters_sha256':measured[0]['queries'][query]['parameters_sha256'],
                'results_sha256':measured[0]['queries'][query]['results_sha256'],
                'explain_examples':[r['queries'][query]['explain'] for r in measured]}
        weights=WORKLOADS[definition['workload']]
        weighted=sum(weights[q]*queries[q]['mean'] for q in QUERY_NAMES)/sum(weights.values())
        loading=[r['collection_creation_seconds']+r['load']['document_transformation_seconds']+r['load']['acknowledged_write_seconds']+r['indexes']['seconds'] for r in measured]
        result[case['name']]={**case,'status':'passed','trials':len(measured),'queries':queries,'weighted_mean_operation_seconds':weighted,
            'loading_seconds':distribution(loading),'acknowledged_write_seconds':distribution([r['load']['acknowledged_write_seconds'] for r in measured]),
            'index_build_seconds':distribution([r['indexes']['seconds'] for r in measured]),
            'logical_source_rows_per_load_second':sum(case['facts']['counts'].values())/sum(loading)*len(loading),
            'storage':{k:distribution([r['storage'][k] for r in measured]) for k in ('data_bytes','allocated_storage_bytes','index_bytes')},
            'client_peak_rss_bytes':max(r['client_memory']['sampled_worker_peak_rss_bytes'] for r in measured),
            'server_sampled_peak_rss_bytes':max((r['server_resources']['sampled_server_peak_rss_bytes'] for r in measured if r['server_resources']['sampled_server_peak_rss_bytes'] is not None),default=None),
            'database_names':[r['database'] for r in measured],'cleanup':[r['cleanup'] for r in measured]}
    baseline=result['baseline']
    if baseline.get('status')!='passed':raise ValueError('A passing baseline is required for performance comparisons')
    csv_baseline=result['csv-import']
    if csv_baseline.get('status')!='passed':raise ValueError('A passing typed CSV import control is required')
    for case in result.values():
        if case.get('status')!='passed':continue
        case['relative_to_baseline']={q:100*(baseline['queries'][q]['median']-case['queries'][q]['median'])/baseline['queries'][q]['median'] for q in QUERY_NAMES}
        case['relative_to_csv_import']={q:100*(csv_baseline['queries'][q]['median']-case['queries'][q]['median'])/csv_baseline['queries'][q]['median'] for q in QUERY_NAMES}
        case['weighted_improvement_vs_csv_percent']=100*(csv_baseline['weighted_mean_operation_seconds']-case['weighted_mean_operation_seconds'])/csv_baseline['weighted_mean_operation_seconds']
        prep=sum(case['preparation'].values())+definition['sampling_and_profiling_seconds']*(case['arm']=='model-pipeline')
        baseline_prep=sum(baseline['preparation'].values())
        extra=prep+case['loading_seconds']['median']-baseline_prep-baseline['loading_seconds']['median']
        saving=baseline['weighted_mean_operation_seconds']-case['weighted_mean_operation_seconds']
        case['estimated_break_even_operations']=math.ceil(max(0.,extra)/saving) if saving>0 else None
        csv_extra=prep+case['loading_seconds']['median']-sum(csv_baseline['preparation'].values())-csv_baseline['loading_seconds']['median']
        csv_saving=csv_baseline['weighted_mean_operation_seconds']-case['weighted_mean_operation_seconds']
        case['estimated_break_even_vs_csv_operations']=math.ceil(max(0.,csv_extra)/csv_saving) if csv_saving>0 else None
        case['break_even_scope']='Estimate under declared operation weights; includes benchmark SQL staging/truth-audit costs, excludes human review, and does not replace a measured production workload.'
    return result


def reports(summary):
    cases=summary['cases'];rows=[];query_rows=[];groups={}
    for name,c in cases.items():
        d=c.get('design') or {};m=c.get('mapping') or {}
        if c.get('status')=='passed':groups.setdefault(d['physical_design_sha256'],[]).append(name)
        rows.append({'case':name,'arm':c['arm'],'status':c['status'],'layout':d.get('layout'),'physical_design_sha256':d.get('physical_design_sha256'),
            'identity_policy':d.get('identity_policy','business-key'),'ingestion_method':(c.get('ingestion') or {}).get('method','canonical-stage'),
            'oracle_corrections':m.get('oracle_corrections',0),'mapping_seconds':c['preparation']['mapping_seconds'],
            'correct_columns':m.get('correct'),'incorrect_columns':m.get('incorrect'),'abstained_columns':m.get('abstained'),
            'blocked_or_ineligible_reason':c.get('blocked_reason') or (d.get('eligibility_reason') if c.get('status')=='ineligible' else None),
            'staging_truth_audit_seconds':c['preparation']['staging_and_truth_validation_seconds'],
            'load_median_seconds':c.get('loading_seconds',{}).get('median'),
            'weighted_mean_operation_ms':c.get('weighted_mean_operation_seconds',0)*1000 if c.get('status')=='passed' else None,
            'data_bytes':c.get('storage',{}).get('data_bytes',{}).get('median'),
            'index_bytes':c.get('storage',{}).get('index_bytes',{}).get('median'),
            'server_peak_rss_bytes':c.get('server_sampled_peak_rss_bytes'),'client_peak_rss_bytes':c.get('client_peak_rss_bytes'),
            'estimated_break_even_operations':c.get('estimated_break_even_operations')})
        rows[-1].update(weighted_improvement_vs_csv_percent=c.get('weighted_improvement_vs_csv_percent'),
            estimated_break_even_vs_csv_operations=c.get('estimated_break_even_vs_csv_operations'))
        for query,v in c.get('queries',{}).items():
            query_rows.append({'case':name,'query':query,'median_ms':v['median']*1000,'p95_ms':v['p95']*1000,'mean_ms':v['mean']*1000,
                'serial_operations_per_second':v['serial_operations_per_second'],'measured_operations':len(v['samples']),
                'median_latency_improvement_percent':c['relative_to_baseline'][query],
                'median_latency_improvement_vs_csv_percent':c['relative_to_csv_import'][query]})
    summary['identical_physical_design_groups']=groups
    notes=[*summary['notes'],
        'Physical design is chosen by one shared rule policy. Identical-design model groups must not be presented as different learned database optimizers or evidence of model-caused query speed differences.',
        'csv-import preserves source headers, uses generated ObjectIds and no custom indexes/validators. String/Int32 types are declared explicitly. This is an automated stored-shape control, not measured Compass importer speed or a claim about its default inference.',
        'baseline uses separate canonical collections, business IDs as _id, schema validators and only mandatory _id indexes. Compared with csv-import, identifier/validation/header conventions differ together; this is not an isolated causal ID effect. Layout controls add workload indexes.',
        'All loaded facts and query/write results passed independent checks. Blocked mappings and ineligible layouts remain visible and receive no speed ranking.',
        'Normal single-client operation timing fully consumes results. SQL checks, write restoration, explain, profiling and index creation are outside query timing. Loading and index creation are reported separately.',
        'Data is loaded and verified before workloads. These are validation-warmed workloads, not cold-cache or concurrent production-throughput measurements. Run order is shuffled with a recorded seed; server/OS cache state is not reset.',
        'The declared weighted mean estimates the chosen operation mix. Best observed layout is descriptive, not a separately trained design selector; do not tune policies using a final research holdout.',
        'Server memory/CPU are whole-process observations including verification and monitoring; CPU/I/O may be unavailable with Docker. Sampled RSS may miss peaks. Client workers contain no encoder session; mapping preparation RAM is not measured per model.',
        'Workload labels are synthetic engineering truth. Current frozen matchers transfer from WDC and may fail on these schemas. Oracle-assisted corrections, when requested, are explicitly counted and are not automatic model success.']
    summary['notes']=notes
    headers=['Pipeline','Status','Layout','Raw mapping correct/total','Mapping (s)','Load median (s)','Weighted operation (ms)','Weighted improvement vs CSV','Oracle fixes']
    table=[]
    for r in rows:
        mapping=cases[r['case']].get('mapping')
        accuracy=f"{mapping['correct']}/{mapping['column_count']}" if mapping else 'declared CSV types' if r['case']=='csv-import' else 'oracle control'
        csv_improvement=r['weighted_improvement_vs_csv_percent']
        table.append([r['case'],r['status'],r['layout'] or '—',accuracy,f"{r['mapping_seconds']:.4f}",f"{r['load_median_seconds']:.4f}" if r['load_median_seconds'] is not None else '—',f"{r['weighted_mean_operation_ms']:.4f}" if r['weighted_mean_operation_ms'] is not None else '—',f'{csv_improvement:.1f}%' if csv_improvement is not None else '—',r['oracle_corrections']])
    doc='<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'"><title>Docify practical database benchmark</title><style>body{font:15px system-ui;max-width:1250px;margin:35px auto;padding:0 24px;color:#20324c}table{border-collapse:collapse;width:100%}td,th{padding:9px;border-bottom:1px solid #dce2ec;text-align:left}th{background:#edf2fb}li{line-height:1.6}h1,h2{color:#334e7a}</style><body><h1>Practical MongoDB benchmark</h1>'
    doc+='<p>Workload: '+html.escape(summary['workload'])+'. Source enrollments: '+str(summary['corpus']['config']['enrollments'])+'.</p>'+table_html(headers,table)
    doc+='<h2>Identical physical designs</h2>'+table_html(['Design SHA-256','Pipelines'],[[k,', '.join(v)] for k,v in groups.items()])
    doc+='<h2>Query and mutation measurements</h2>'+table_html(['Pipeline','Operation','Median ms','p95 ms','Median improvement vs business-ID baseline','Median improvement vs CSV'],[[r['case'],r['query'],f"{r['median_ms']:.4f}",f"{r['p95_ms']:.4f}",f"{r['median_latency_improvement_percent']:.1f}%",f"{r['median_latency_improvement_vs_csv_percent']:.1f}%"] for r in query_rows])
    doc+='<h2>Interpretation</h2><ul>'+''.join('<li>'+html.escape(n)+'</li>' for n in notes)+'</ul></body></html>'
    md=['# Practical MongoDB benchmark','',f"Workload: {summary['workload']}. Source enrollments: {summary['corpus']['config']['enrollments']}.",'','| '+' | '.join(headers)+' |','| '+' | '.join('---' for _ in headers)+' |']
    md+=['| '+' | '.join(str(v) for v in row)+' |' for row in table]
    md+=['','## Interpretation','',*['- '+n for n in notes],'']
    return {'summary.json':summary,'results.csv':csv_text(rows,list(rows[0])),
        'queries.csv':csv_text(query_rows,list(query_rows[0])) if query_rows else '', 'report.html':doc,'report.md':'\n'.join(md)}
