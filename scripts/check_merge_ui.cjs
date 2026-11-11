/* DOM-contract smoke check, not a rendered browser test. No Node dependencies.
   Start Docify first, then: node scripts/check_merge_ui.cjs [http://127.0.0.1:8000]
   Only synthetic bundled data is sent to local preview endpoints; never imports. */
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const assert = require("node:assert/strict");
const base = process.argv[2] || "http://127.0.0.1:8000";
if (!/^http:\/\/(127\.0\.0\.1|localhost)(:\d+)?$/.test(base)) throw new Error("Use a local Docify URL");
const root = path.resolve(__dirname, "../docify/static");
const nodes = [];
class Element {
  constructor(tag) { this.tagName=tag; this.children=[]; this.attributes={}; this.listeners={}; this.value=""; this.disabled=false; this.checked=false; this.hidden=false; this.files=[]; nodes.push(this); }
  append(...children) { this.children.push(...children); }
  replaceChildren(...children) { this.children=children; }
  setAttribute(key,value) { this.attributes[key]=value; }
  getAttribute(key) { return this.attributes[key] ?? null; }
  addEventListener(event,handler) { (this.listeners[event] ||= []).push(handler); }
  scrollIntoView() {}
  set innerHTML(value) { throw new Error("Use textContent for untrusted input"); }
}
const ids = {};
const html = fs.readFileSync(path.join(root,"index.html"),"utf8");
for (const match of html.matchAll(/<([a-z][a-z0-9]*)\b([^>]*\bid="([^"]+)"[^>]*)>/g)) {
  assert(!ids[match[3]], "Duplicate DOM ID");
  const el = ids[match[3]] = new Element(match[1]);
  const tab = match[2].match(/data-tab="([^"]+)"/);
  if (tab) el.setAttribute("data-tab",tab[1]);
  if (tab) el.dataset={tab:tab[1]};
  el.hidden=/\bhidden\b/.test(match[2]); el.disabled=/\bdisabled\b/.test(match[2]);
}
ids["workflow-mode"].value="flat";
const document = {
  createElement:tag=>new Element(tag),
  getElementById:id=>{ assert(ids[id], `Missing DOM ID: ${id}`); return ids[id]; },
  querySelectorAll:selector=>selector==="[data-tab]"?nodes.filter(n=>n.dataset?.tab):nodes.filter(n=>["button","input","select","textarea"].includes(n.tagName))
};
const context=vm.createContext({document,structuredClone,FormData,URLSearchParams,console,fetch:(url,options)=>fetch(base+url,options)});
vm.runInContext(fs.readFileSync(path.join(root,"app.js"),"utf8"),context);
vm.runInContext(fs.readFileSync(path.join(root,"merge-ui.js"),"utf8"),context);
vm.runInContext(fs.readFileSync(path.join(root,"pipeline-ui.js"),"utf8"),context);
vm.runInContext(fs.readFileSync(path.join(root,"history-ui.js"),"utf8"),context);
vm.runInContext(fs.readFileSync(path.join(root,"preflight-ui.js"),"utf8"),context);
vm.runInContext(fs.readFileSync(path.join(root,"unique-ui.js"),"utf8"),context);
vm.runInContext(fs.readFileSync(path.join(root,"pipeline-history-ui.js"),"utf8"),context);
vm.runInContext(fs.readFileSync(path.join(root,"pipeline-transfer-ui.js"),"utf8"),context);
vm.runInContext(fs.readFileSync(path.join(root,"preview-browser-ui.js"),"utf8"),context);
const evaluate=code=>vm.runInContext(code,context);
async function json(url,options) { const r=await fetch(base+url,options); const data=await r.json(); assert(r.ok,JSON.stringify(data));return data; }
const post=body=>({method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
const sessions=[];
(async()=>{
  try {
    context.fixture=await json("/api/merge-demo",{method:"POST"}); sessions.push(context.fixture.session_id);
    evaluate('$("workflow-mode").value="merge";loadAnalysis(fixture);state.merge.sources.forEach(s=>s.mappings.forEach(m=>m.confirmed=!!m.target));');
    const plan=JSON.parse(JSON.stringify(evaluate("mergePlan()")));
    assert.equal(plan.relationships[0].target,"address");
    assert.equal(plan.relationships[0].cardinality,"one");
    assert.equal(plan.relationships[1].cardinality,"many");
    assert.equal(plan.relationships[1].child_key,"enrollment_id");
    context.preview=await json(`/api/sessions/${context.fixture.session_id}/merge-preview`,post(plan));
    assert.equal(context.preview.summary.accepted,2);
    assert.equal(context.preview.summary.unmatched,1);
    evaluate('showPreview(preview);state.health={mongodb_configured:true,destination:{database:"docify_demo",collection:"students_v03"}};$("confirm-import").checked=true;updateImport();');
    assert.equal(ids["import-button"].disabled,true);
    await evaluate('browsePreviewRecords("accepted")');
    assert.equal(evaluate('state.previewBrowser.page.matched_count'),2);
    ids["preview-query"].value="Ana";ids["preview-query"].listeners.input[0]();
    assert.equal(ids["preview-filter-export"].hidden,true);
    await evaluate('applyPreviewFilters()');
    assert.equal(evaluate('state.previewBrowser.page.matched_count'),1);
    assert.equal(evaluate('state.result.summary.accepted'),2);
    assert(ids["preview-import-scope"].textContent.includes("all 2 accepted"));
    assert.equal((await json(ids["preview-filter-export"].href)).records.length,1);
    const normalFetch=context.fetch;let releaseOld=null;let held=false;
    context.fetch=(url,options)=>url.includes("/records?")&&url.includes("q=Ana")&&!held?(held=true,new Promise((resolve,reject)=>{releaseOld=()=>normalFetch(url,options).then(resolve,reject);})):normalFetch(url,options);
    const older=evaluate('browsePreviewRecords("accepted")');
    assert(releaseOld);
    await evaluate('browsePreviewRecords("rejected")');
    releaseOld();await older;context.fetch=normalFetch;
    assert.equal(evaluate('state.previewBrowser.kind'),"rejected");
    assert.equal(evaluate('state.previewBrowser.page.kind'),"rejected");
    assert.equal(ids.results.attributes["aria-labelledby"],"rejected-tab");
    await evaluate('browsePreviewRecords("accepted")');
    context.review={comparison_id:"contract-only",preview_id:context.preview.preview_id,expires_at:new Date(Date.now()+600000).toISOString(),
      destination:{database:"docify_demo",collection:"students_v03"},summary:{new:1,changed:1,unchanged:1,relationship_removals:0},
      changes:[{kind:"changed",key:"00102",fields:[{path:"gpa",before_exists:true,before:3.2,after_exists:true,after:3.6}]}],note:"Synthetic UI fixture; no MongoDB connection."};
    context.review.destination_validation={status:"passed",checked:2,passed:2,failed:0,warnings:0,skipped_existing:0,unchanged_skipped:1,can_import:true,requires_unchecked_confirmation:false,issues:[],note:"Synthetic schema check",rule_source:"existing_collection",validation_level:"strict",validation_action:"error"};
    context.review.unique_validation={status:"passed",checked_indexes:2,planned_documents:2,conflicts:0,can_import:true,requires_unchecked_confirmation:false,issues:[],unchecked_indexes:[],note:"Synthetic unique-index check"};
    evaluate('showDatabaseReview(review);$("confirm-db-changes").checked=true;$("confirm-import").checked=true;updateImport();');
    assert.equal(ids["import-button"].disabled,false);
    evaluate('review.destination_validation.status="blocked";review.destination_validation.failed=1;review.destination_validation.can_import=false;showDatabaseReview(review);$("confirm-db-changes").checked=true;$("confirm-import").checked=true;$("confirm-unchecked-validation").checked=true;updateImport();');
    assert.equal(ids["import-button"].disabled,true);
    assert.equal(ids["confirm-unchecked-validation-wrap"].hidden,true);
    evaluate('review.destination_validation.status="unavailable";review.destination_validation.requires_unchecked_confirmation=true;showDatabaseReview(review);$("confirm-db-changes").checked=true;$("confirm-import").checked=true;updateImport();');
    assert.equal(ids["import-button"].disabled,true);
    assert.equal(ids["confirm-unchecked-validation-wrap"].hidden,false);
    evaluate('$("confirm-unchecked-validation").checked=true;updateImport();');
    assert.equal(ids["import-button"].disabled,false);
    evaluate('review.destination_validation.status="passed";review.destination_validation.can_import=true;review.unique_validation.status="blocked";review.unique_validation.can_import=false;review.unique_validation.conflicts=1;review.unique_validation.issues=[{index:"<b>email</b>",fields:["email"],key:"00103",source:{file_name:"students.csv",location:"row 4"},message:"Existing unique value"}];showDatabaseReview(review);$("confirm-db-changes").checked=true;$("confirm-import").checked=true;$("confirm-unchecked-indexes").checked=true;updateImport();');
    assert.equal(ids["import-button"].disabled,true);
    assert.equal(ids["confirm-unchecked-indexes-wrap"].hidden,true);
    evaluate('review.unique_validation.status="unavailable";review.unique_validation.requires_unchecked_confirmation=true;review.unique_validation.issues=[];review.unique_validation.unchecked_indexes=[{index:"partial_email",reason:"Partial index unchecked"}];showDatabaseReview(review);$("confirm-db-changes").checked=true;$("confirm-import").checked=true;$("confirm-unchecked-validation").checked=true;updateImport();');
    assert.equal(ids["import-button"].disabled,true);
    assert.equal(ids["confirm-unchecked-indexes-wrap"].hidden,false);
    evaluate('$("confirm-unchecked-indexes").checked=true;updateImport();');
    assert.equal(ids["import-button"].disabled,false);
    ids["compare-collection"].listeners.input[0]();
    assert.equal(ids["import-button"].disabled,true);
    assert.equal(ids["confirm-unchecked-validation"].checked,false);
    assert.equal(ids["confirm-unchecked-indexes"].checked,false);
    assert.equal(ids["database-review-panel"].hidden,true);
    evaluate('invalidate();');
    assert.equal(ids["import-button"].disabled,true);
    assert.equal(ids.preview.hidden,true);
    // A newly selected resolution must survive preview invalidation.
    context.preview.conflicts=[{conflict_id:"test-conflict",key:"00101",target:"address",scope:"source_2",resolved:false,
      candidates:[{source_id:"keep",source:{file_name:"addresses.json",location:"/0"},document:{city:"Test"}}]}];
    context.preview.summary.unresolved_conflicts=1;
    evaluate('showPreview(preview);$("confirm-import").checked=true;updateImport();');
    assert.equal(ids["import-button"].disabled,true);
    const selector=nodes.filter(n=>n.attributes["aria-label"]==="Resolve address for 00101").at(-1);
    selector.value="keep"; selector.listeners.change[0]();
    assert.equal(evaluate('state.merge.resolutions["test-conflict"].source_id'),"keep");
    assert.equal(ids["merge-conflicts-panel"].hidden,false);
    // Save configuration, load renamed/reordered uploads, and apply saved roles.
    context.preview=await json(`/api/sessions/${context.fixture.session_id}/merge-preview`,post(plan));
    evaluate('showPreview(preview);$("pipeline-name").value="UI contract pipeline";$("compare-database").value="docify_demo";$("compare-collection").value="students_v03";');
    await evaluate('saveCurrentPipeline(false)');
    assert(evaluate('state.pipeline.active.id'));
    context.savedId=evaluate('state.pipeline.active.id');
    evaluate('$("pipeline-name").value="<img src=x> Revised pipeline";');
    await evaluate('saveCurrentPipeline(true)');
    evaluate('state.pipelineHistory.selected=savedId;');
    await evaluate('loadPipelineVersions(1)');
    assert.equal(evaluate('state.pipelineHistory.listing.current_version'),2);
    assert.equal(evaluate('state.pipelineHistory.snapshot.version'),1);
    assert.equal(ids["pipeline-restore"].disabled,true);
    assert(nodes.some(n=>n.textContent==="CHANGED · /name"));
    evaluate('$("pipeline-restore-ack").checked=true;updatePipelineHistoryControls();');
    assert.equal(ids["pipeline-restore"].disabled,false);
    await evaluate('restorePipelineVersion()');
    assert.equal(evaluate('state.pipelineHistory.listing.current_version'),3);
    assert.equal(evaluate('state.pipelineHistory.snapshot.version'),3);
    assert.equal(evaluate('state.pipeline.active'),null);
    assert.equal(ids["pipeline-restore-ack"].checked,false);
    assert.equal(ids["pipeline-restore"].disabled,true);
    assert.equal(ids["import-button"].disabled,true);
    assert.equal((await json(`/api/pipelines/${context.savedId}/versions/1/export`)).version,1);
    const portable=await json(`/api/pipelines/${context.savedId}/versions/1/bundle`);
    assert.equal(portable.format,"docify.pipeline");
    assert.equal(portable.definition.plan.reviewed,false);
    const TransferFile=globalThis.File||require("node:buffer").File;
    context.transferFile=new TransferFile([JSON.stringify(portable)],"students.bundle.json",{type:"application/json"});
    ids["pipeline-file"].files=[context.transferFile];ids["pipeline-file"].listeners.change[0]();
    await evaluate('previewPipelineFile()');
    assert.equal(ids["pipeline-file-save"].disabled,true);
    assert.equal(ids["pipeline-file-database"].value,"");
    assert.equal(ids["pipeline-file-collection"].value,"");
    evaluate('$("pipeline-file-ack").checked=true;updatePipelineTransferControls();');
    assert.equal(ids["pipeline-file-save"].disabled,true);
    ids["pipeline-file-database"].value="docify_demo";ids["pipeline-file-database"].listeners.input[0]();
    ids["pipeline-file-collection"].value="students_copied";ids["pipeline-file-collection"].listeners.input[0]();
    assert.equal(ids["pipeline-file-ack"].checked,false);
    evaluate('$("pipeline-file-name").value="Copied workflow";$("pipeline-file-ack").checked=true;updatePipelineTransferControls();');
    assert.equal(ids["pipeline-file-save"].disabled,false);
    await evaluate('savePipelineFile()');
    assert.notEqual(evaluate('state.pipeline.selected'),context.savedId);
    assert.equal(evaluate('state.pipelineHistory.snapshot.version'),1);
    assert.equal(evaluate('state.pipelineTransfer.review'),null);
    assert.equal(ids["pipeline-file-save"].disabled,true);
    await evaluate('previewPipelineFile()');
    context.discardedReview=evaluate('state.pipelineTransfer.review.review_id');
    await json(`/api/pipeline-imports/${context.discardedReview}`,{method:"DELETE"});
    evaluate('$("pipeline-file-database").value="docify_demo";$("pipeline-file-collection").value="students_copied";$("pipeline-file-ack").checked=true;');
    await assert.rejects(evaluate('savePipelineFile()'),/expired|discarded|already saved/);
    assert.equal(evaluate('state.pipelineTransfer.review'),null);
    assert.equal(ids["pipeline-file-save"].disabled,true);
    context.fixture=await json("/api/pipeline-demo",{method:"POST"});sessions.push(context.fixture.session_id);
    evaluate('loadAnalysis(fixture);');
    await evaluate('matchSelectedPipeline()');
    assert.equal(evaluate('state.pipeline.bindings.role_1'),"source_2");
    const inspected=await evaluate('api(`/api/sessions/${state.session.session_id}/pipeline-inspect/${state.pipeline.loaded.id}`,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(bindingRequest(true))})');
    context.inspected=inspected;evaluate('renderDrift(inspected);$("pipeline-ack").checked=true;updatePipelineControls();');
    assert.equal(ids["pipeline-apply"].disabled,false);
    await evaluate('applySavedPipeline()');
    assert.equal(evaluate('state.merge.main'),"source_2");
    assert.equal(evaluate('state.merge.sources.find(s=>s.dataset_id==="source_1").relation.target'),"enrollments");
    const nextPlan=JSON.parse(JSON.stringify(evaluate('mergePlan()')));
    const nextPreview=await json(`/api/sessions/${context.fixture.session_id}/merge-preview`,post(nextPlan));
    assert.equal(nextPreview.summary.accepted,3);
    assert.equal(nextPreview.summary.attached_records,7);
    context.fixture=await json("/api/demo",{method:"POST"}); sessions.push(context.fixture.session_id);
    evaluate('$("workflow-mode").value="flat";loadAnalysis(fixture);');
    assert.equal(ids["merge-workspace"].hidden,true);
    assert.equal(ids["flat-review"].hidden,false);
    assert.equal(ids["unmatched-tab"].hidden,true);
    await evaluate('refreshHistory()');
    assert.equal(evaluate('state.history.imports.length'),0);
    context.historyFixture={run_id:"a".repeat(32),started_at:new Date().toISOString(),status:"partial",destination:{database:"docify_demo",collection:"students_v04"},pipeline:{name:"Students",version:1},
      counts:{inserted:0,modified:1,unchanged:1,failed:1,known:true},sample_limit:100,
      report:{failed:[{key:"<img src=x>",code:121,source:{file_name:"students.csv",location:"line 4"},message:"Validator rejected this document",issues:[{field:"gpa",expected:"minimum: 3.0",received_type:"double",received_value:2.9,value_available:true}]}]}};
    evaluate('showHistoryRun(historyFixture)');
    assert.equal(ids["history-pipeline-version"].hidden,true);
    evaluate('historyFixture.pipeline.id=savedId;showHistoryRun(historyFixture)');
    assert.equal(ids["history-pipeline-version"].hidden,false);
    assert.equal(ids["history-pipeline-version"].href,`/api/pipelines/${context.savedId}/versions/1/export`);
    assert.equal(ids["history-detail"].hidden,false);
    assert.equal(ids["history-failed-export"].href,"/api/imports/"+"a".repeat(32)+"/failed");
    assert.equal(ids["history-failed-export"].hidden,false);
    assert(nodes.some(n=>n.textContent==="gpa · Expected minimum: 3.0; received type double."));
    evaluate('invalidate()');
    assert.equal(ids["history-detail"].hidden,false);
    evaluate('historyFixture.status="uncertain";historyFixture.counts.known=false;historyFixture.counts.failed=0;historyFixture.report.failed=[];showHistoryRun(historyFixture)');
    assert.equal(ids["history-failed-export"].hidden,true);
    assert(ids["history-detail-stats"].children.some(n=>n.children.some(c=>c.textContent==="Unknown")));
    context.largeAnalysis=await json("/api/preview-browser-demo",{method:"POST"});sessions.push(context.largeAnalysis.session_id);
    const largeSchema=context.largeAnalysis.schema;
    const largePlan={schema:largeSchema,reviewed:true,mappings:["source_1","source_2"].flatMap(dataset=>["student_id","name","score"].map(name=>({dataset_id:dataset,source:name,target:name,confirmed:true})))};
    context.largePreview=await json(`/api/sessions/${context.largeAnalysis.session_id}/preview`,post(largePlan));
    assert.equal(context.largePreview.accepted.length,100);
    evaluate('loadAnalysis(largeAnalysis);showPreview(largePreview);');
    await evaluate('browsePreviewRecords("accepted")');
    assert.equal(evaluate('state.previewBrowser.page.records.length'),25);
    evaluate('state.previewBrowser.offset=100;');await evaluate('browsePreviewRecords("accepted")');
    assert.equal(evaluate('state.previewBrowser.page.records[0].document.student_id'),"00100");
    ids["preview-query"].value="00135";ids["preview-query"].listeners.input[0]();await evaluate('applyPreviewFilters()');
    assert.equal(evaluate('state.previewBrowser.page.matched_count'),1);
    assert.equal(evaluate('state.previewBrowser.page.records[0].document.student_id'),"00135");
    assert(ids["confirm-import-label"].textContent.includes("all 150 accepted"));
    assert.equal(ids["import-button"].disabled,true);
    await evaluate('browsePreviewRecords("rejected")');
    ids["preview-error-field"].value="score";ids["preview-error-code"].value="required";await evaluate('applyPreviewFilters()');
    assert.equal(evaluate('state.previewBrowser.page.matched_count'),1);
    await evaluate('browsePreviewRecords("duplicates")');
    assert.equal(evaluate('state.previewBrowser.page.matched_count'),1);
    await evaluate('browsePreviewRecords("validator")');
    assert.equal(ids["preview-browse-controls"].hidden,true);
    console.log("PASS: real preview/history APIs, search and pages beyond 100, filtered downloads, full-batch labels, stale-response guards, schema/unique gates, pipeline restore/transfer, safe text rendering and flat-mode switching. No MongoDB writes.");
  } finally { for (const sid of sessions) await fetch(`${base}/api/sessions/${sid}`,{method:"DELETE"}); }
})().catch(error=>{console.error(error);process.exitCode=1;});
