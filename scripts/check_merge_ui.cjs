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
}
const ids = {};
const html = fs.readFileSync(path.join(root,"index.html"),"utf8");
for (const match of html.matchAll(/<([a-z]+)\b([^>]*\bid="([^"]+)"[^>]*)>/g)) {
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
const context=vm.createContext({document,structuredClone,FormData,console,fetch:(url,options)=>fetch(base+url,options)});
vm.runInContext(fs.readFileSync(path.join(root,"app.js"),"utf8"),context);
vm.runInContext(fs.readFileSync(path.join(root,"merge-ui.js"),"utf8"),context);
vm.runInContext(fs.readFileSync(path.join(root,"pipeline-ui.js"),"utf8"),context);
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
    context.review={comparison_id:"contract-only",preview_id:context.preview.preview_id,expires_at:new Date(Date.now()+600000).toISOString(),
      destination:{database:"docify_demo",collection:"students_v03"},summary:{new:1,changed:1,unchanged:1,relationship_removals:0},
      changes:[{kind:"changed",key:"00102",fields:[{path:"gpa",before_exists:true,before:3.2,after_exists:true,after:3.6}]}],note:"Synthetic UI fixture; no MongoDB connection."};
    evaluate('showDatabaseReview(review);$("confirm-db-changes").checked=true;$("confirm-import").checked=true;updateImport();');
    assert.equal(ids["import-button"].disabled,false);
    ids["compare-collection"].listeners.input[0]();
    assert.equal(ids["import-button"].disabled,true);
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
    console.log("PASS: real preview API, nested counts, database-review gating and invalidation, resolution retention, saved pipeline matching/application, next-batch counts, and flat-mode switching. No database writes.");
  } finally { for (const sid of sessions) await fetch(`${base}/api/sessions/${sid}`,{method:"DELETE"}); }
})().catch(error=>{console.error(error);process.exitCode=1;});
