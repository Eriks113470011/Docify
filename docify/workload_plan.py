"""Offline, reviewable practical benchmark plans; no database connection."""
from __future__ import annotations

import hashlib
from contextlib import closing
from pathlib import Path
import time

from . import __version__
from .benchmark_protocol import model_inventory
from .benchmark_support import file_sha, read_json, write_json
from .matching_model import digest
from .wdc_experiments import code_hashes
from .workload_data import Corpus, build_stage, load_school, oracle_mappings
from .workload_design import CSV_LAYOUT, PHYSICAL_LAYOUTS, LAYOUTS, WORKLOADS, choose_design, describe_stage, design_for
from .workload_mapping import FIVE_MODELS, mapping_cases, run_mapper
from .workload_mongo import csv_fields, readonly_stage

MODULES = ("workload_data.py","workload_mapping.py","workload_design.py","workload_queries.py","workload_mongo.py",
    "workload_plan.py","workload_worker.py","workload_runner.py","workload_reports.py","workload_suite.py","workload_compass.py")


def implementation_hashes():
    return {**code_hashes(), **{name:hashlib.sha256(Path(__file__).with_name(name).read_bytes()).hexdigest() for name in MODULES}}


def prepare_database_plan(manifest, *, model_paths, encoder_path, output, workload="student-read", mapping_policy="strict", margin=0., max_children=10_000):
    if output.exists(): raise ValueError("Choose a new database-plan directory")
    if workload not in WORKLOADS or mapping_policy not in {"strict","oracle-assisted"}: raise ValueError("Unsupported workload or mapping policy")
    if type(margin) not in (int,float) or not 0<=margin<=.5 or type(max_children) is not int or not 1<=max_children<=50_000:
        raise ValueError("Invalid mapping margin or embedded-child budget")
    corpus,corpus_sha=load_school(manifest)
    models,inventory=model_inventory(model_paths) if model_paths else ([],[])
    if any(m["kind"] not in FIVE_MODELS for m in inventory): raise ValueError("Use only the five declared practical model kinds")
    encoder_identity=None
    if any(m.format=="docify.semantic-pair-matcher" for m in models):
        if encoder_path is None: raise ValueError("Semantic practical plans require a prepared local --encoder")
        from .semantic_encoder import verify_encoder
        encoder_identity=verify_encoder(encoder_path)
    before=time.perf_counter()
    output.parent.mkdir(parents=True,exist_ok=True);output.mkdir(mode=0o700)
    write_json(output/"run-state.json",{"status":"preparing"})
    try:
        started=time.perf_counter()
        facts=build_stage(manifest,corpus,oracle_mappings(corpus),output/"oracle.sqlite")
        oracle_stage_seconds=time.perf_counter()-started
        with closing(readonly_stage(output/"oracle.sqlite")) as connection: profile=describe_stage(connection,max_children=max_children)
        cases=[]
        oracle_artifact={"path":"oracle.sqlite","sha256":file_sha(output/"oracle.sqlite")}
        csv_design=design_for(CSV_LAYOUT,workload=workload,profile=profile,indexes='minimal',source_fields=csv_fields(corpus))
        cases.append({'name':'csv-import','arm':'csv-import-control','status':'ready','stage':oracle_artifact,'facts':facts,
            'design':csv_design,'mapping':None,'preparation':{'mapping_seconds':0.,'staging_and_truth_validation_seconds':oracle_stage_seconds,'planner_seconds':0.},
            'ingestion':{'method':'automated-typed-csv','field_types':'String; credits and grade Int32',
                'source_headers_preserved':True,'compass_client_measured':False,
                'scope':'Emulates the stored shape of a typed Compass CSV import; does not time the Compass application or its type inference.'}})
        for name,layout,indexes in [("baseline","referenced","minimal"),*(('layout-'+layout,layout,'workload') for layout in LAYOUTS)]:
            design=design_for(layout,workload=workload,profile=profile,indexes=indexes)
            cases.append({"name":name,"arm":"baseline" if name=="baseline" else "layout-control","status":"ready" if design["eligible"] else "ineligible",
                "stage":oracle_artifact,"facts":facts,"design":design,"mapping":None,
                "preparation":{"mapping_seconds":0.,"staging_and_truth_validation_seconds":oracle_stage_seconds,"planner_seconds":0.}})
        sampling_seconds=0.
        if models:
            started=time.perf_counter();samples,entries=mapping_cases(manifest,corpus);sampling_seconds=time.perf_counter()-started
            for model in models:
                mappings,audit=run_mapper(samples,entries,model,encoder_path=encoder_path,margin=margin,oracle_assisted=mapping_policy=="oracle-assisted")
                name='model-'+audit['model'];stage=output/(name+'.sqlite')
                case={"name":name,"arm":"model-pipeline","status":"blocked","mapping":audit,"stage":None,"facts":None,"design":None,
                    "preparation":{"mapping_seconds":audit['scoring_seconds'],"staging_and_truth_validation_seconds":0.,"planner_seconds":0.}}
                started=time.perf_counter()
                try:
                    actual=build_stage(manifest,corpus,mappings,stage)
                    case['preparation']['staging_and_truth_validation_seconds']=time.perf_counter()-started
                    if actual!=facts:raise ValueError("Model pipeline does not preserve every logical source fact")
                    started=time.perf_counter()
                    with closing(readonly_stage(stage)) as connection: model_profile=describe_stage(connection,max_children=max_children)
                    design=choose_design(model_profile,workload)
                    case['preparation']['planner_seconds']=time.perf_counter()-started
                    case.update(status='ready',stage={"path":stage.name,"sha256":file_sha(stage)},facts=actual,design=design)
                except ValueError as error:
                    case['preparation']['staging_and_truth_validation_seconds']=time.perf_counter()-started
                    case['blocked_reason']=str(error);stage.unlink(missing_ok=True)
                cases.append(case)
        definition={"format":"docify.database-plan","format_version":2,"docify_version":__version__,
            "manifest":str(manifest.resolve()),"manifest_sha256":corpus_sha,"corpus":corpus.model_dump(),"models":inventory,
            "encoder":str(encoder_path.resolve()) if encoder_identity else None,"encoder_identity":encoder_identity,
            "workload":workload,"mapping_policy":mapping_policy,"minimum_margin":margin,"cases":cases,
            "sampling_and_profiling_seconds":sampling_seconds,"preparation_seconds":time.perf_counter()-before,
            "implementation_sha256":implementation_hashes(),
            "notes":["Synthetic engineering workload; no new real-data generalization or independent research holdout claim.",
                "csv-import streams the pinned CSVs into separate collections with source headers, generated ObjectIds, explicit String/Int32 types, no custom indexes and no validators. Query adapters use business fields and preserve identical results.",
                "CSV loading times measure this Python importer, not Compass GUI import time. Compass type inference/defaults are not assumed; an optional manual import parity check is available.",
                "Experimental CLI planner/loader benchmark, not production UI integration. Preparation includes SQL staging and truth-audit overhead, reported separately from MongoDB operations.",
                "The five frozen column matchers use a shared rule-based physical planner, not five trained physical-design models.",
                "Every accepted pipeline preserves all source facts. Invalid automatic mappings are blocked, not silently repaired or benchmarked on fewer rows.",
                "Oracle-assisted corrections are optional and explicit. They are not automatic model success or measured human review time.",
                "Identical correct mappings and workloads may produce identical physical designs. Compare layout controls to separate shared design/index effects from model effects."]}
        if load_school(manifest)[1]!=corpus_sha or (model_paths and model_inventory(model_paths)[1]!=inventory):raise ValueError("Corpus or models changed while planning")
        if encoder_identity:
            from .semantic_encoder import verify_encoder
            if verify_encoder(encoder_path)!=encoder_identity:raise ValueError("Encoder changed while planning")
        write_json(output/"plan.json",{"definition":definition,"sha256":digest(definition)})
        write_json(output/"run-state.json",{"status":"complete","plan_sha256":digest(definition)})
        return definition
    except BaseException as error:
        write_json(output/"run-state.json",{"status":"failed","error_type":type(error).__name__,"message":str(error)})
        raise


def read_database_plan(path, *, check_sources=True):
    raw=read_json(path)
    if not isinstance(raw,dict) or set(raw)!={"definition","sha256"} or not isinstance(raw['definition'],dict):raise ValueError("Invalid sealed database plan")
    d=raw['definition']
    if raw['sha256']!=digest(d) or d.get('format')!='docify.database-plan' or type(d.get('format_version')) is not int or d['format_version']!=2:raise ValueError("Database-plan format/checksum mismatch; prepare a new plan with this version")
    if d.get('implementation_sha256')!=implementation_hashes():raise ValueError("Benchmark implementation changed; prepare a new plan")
    validated_corpus=Corpus.model_validate(d.get('corpus'))
    if d.get('workload') not in WORKLOADS or d.get('mapping_policy') not in {'strict','oracle-assisted'}:raise ValueError("Invalid plan workload/policy")
    cases=d.get('cases')
    valid_names={'csv-import','baseline',*('layout-'+layout for layout in LAYOUTS),*('model-'+kind for kind in FIVE_MODELS)}
    if not isinstance(cases,list) or not 5<=len(cases)<=10 or len({c.get('name') for c in cases})!=len(cases):raise ValueError("Invalid practical case inventory")
    required={'csv-import','baseline',*('layout-'+layout for layout in LAYOUTS)}
    expected=required|{'model-'+m['kind'] for m in d.get('models',[])}
    if {c.get('name') for c in cases}!=expected:raise ValueError('Case inventory differs from the baseline, controls and frozen models')
    reference=next(c for c in cases if c['name']=='baseline').get('facts')
    expected_counts={name:source['rows'] for name,source in d['corpus']['sources'].items()}
    if not isinstance(reference,dict) or reference.get('counts')!=expected_counts:raise ValueError('Logical source population differs from the plan')
    for c in cases:
        if c.get('name') not in valid_names or c.get('status') not in {'ready','ineligible','blocked'}:raise ValueError("Invalid practical case")
        if c['status']!='ready':continue
        if c.get('facts')!=reference:raise ValueError('Compared cases must preserve the same complete business facts')
        design=c.get('design',{});stage=c.get('stage',{})
        if stage.get('path') not in {'oracle.sqlite',*('model-'+kind+'.sqlite' for kind in FIVE_MODELS)}:raise ValueError("Invalid staging path")
        file=path.parent/stage['path']
        if file.is_symlink() or not file.is_file() or file.stat().st_size>1024**3 or file_sha(file)!=stage.get('sha256'):raise ValueError("Staging identity or file budget changed")
        if design.get('layout') not in PHYSICAL_LAYOUTS or design.get('indexes') not in {'minimal','workload'} or design.get('workload')!=d['workload']:raise ValueError("Invalid physical design")
        if (c['name']=='csv-import') != (design['layout']==CSV_LAYOUT):raise ValueError('CSV import identity differs from its control arm')
        if design['layout']==CSV_LAYOUT and design.get('source_fields')!=csv_fields(validated_corpus):raise ValueError('CSV source field contract changed')
        canonical=design_for(design['layout'],workload=d['workload'],profile=design['profile'],indexes=design['indexes'],source_fields=design.get('source_fields'))
        if any(design.get(key)!=canonical[key] for key in ('physical_design_sha256','secondary_indexes','workload_weights','eligible')) or not design['eligible']:raise ValueError("Physical design differs from declared policy")
        if design['layout']==CSV_LAYOUT and any(design.get(k)!=canonical[k] for k in ('identity_policy','schema_validation')):raise ValueError('CSV identity/validation policy changed')
    if check_sources:
        corpus,sha=load_school(Path(d['manifest']))
        if sha!=d['manifest_sha256'] or corpus.model_dump()!=d['corpus']:raise ValueError("Plan corpus changed")
        if d['models'] and model_inventory([Path(m['path']) for m in d['models']])[1]!=d['models']:raise ValueError("Plan model identities changed")
        if d['encoder_identity']:
            from .semantic_encoder import verify_encoder
            if verify_encoder(Path(d['encoder']))!=d['encoder_identity']:raise ValueError("Plan encoder changed")
    return d,raw['sha256']
