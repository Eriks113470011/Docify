"use strict";

state.pipeline = {list:[],selected:"",active:null,loaded:null,bindings:{},replacements:{},ignored:new Set(),inspection:null};

function fillDestinationDefaults() {
  if(!state.health)return;
  if(!$("compare-database").value)$("compare-database").value=state.health.destination.database;
  if(!$("compare-collection").value)$("compare-collection").value=state.health.destination.collection;
}
function runDestination(){return {database:$("compare-database").value.trim(),collection:$("compare-collection").value.trim()};}
function invalidateComparison(){state.optimizedReviewId=null;state.comparison=null;$("confirm-db-changes").checked=false;$("database-review-panel").hidden=true;if(typeof invalidateDestinationValidation==="function")invalidateDestinationValidation();if(typeof invalidateUniqueValidation==="function")invalidateUniqueValidation();}
function renderPipelineVisibility(){$("pipeline-workspace").hidden=!state.session;}
function onPipelineAnalysis(){
  state.pipeline.active=null;state.pipeline.loaded=null;state.pipeline.inspection=null;state.pipeline.bindings={};state.pipeline.replacements={};state.pipeline.ignored=new Set();
  $("pipeline-bindings-panel").hidden=true;$("pipeline-active").textContent="No saved pipeline applied.";invalidateComparison();renderPipelineVisibility();updatePipelineControls();
}
function updatePipelineControls(){
  const usable=!!state.result&&!state.result.summary.unresolved_conflicts&&state.result.summary.accepted>0;
  $("pipeline-save").disabled=state.busy||!usable;
  $("pipeline-update").disabled=state.busy||!usable||!state.pipeline.active;
  $("pipeline-match").disabled=state.busy||!state.session||!state.pipeline.selected;
  $("pipeline-inspect").disabled=state.busy||!state.pipeline.loaded;
  $("pipeline-apply").disabled=state.busy||!state.pipeline.inspection||state.pipeline.inspection.drift.some(d=>d.blocking)||!$("pipeline-ack").checked;
  $("compare-button").disabled=state.busy||!usable||!state.health?.mongodb_configured||!state.schema?.record_key;
  if(typeof updatePipelineHistoryControls==="function")updatePipelineHistoryControls();
  if(typeof updatePipelineTransferControls==="function")updatePipelineTransferControls();
}
async function refreshPipelines(selected=state.pipeline.selected){
  const data=await api("/api/pipelines");state.pipeline.list=data.pipelines;
  state.pipeline.selected=data.pipelines.some(p=>p.id===selected)?selected:"";
  options($("pipeline-list"),[["","Choose a saved pipeline"],...data.pipelines.map(p=>[p.id,`${p.name} (v${p.version})`])],state.pipeline.selected);
  if(typeof syncPipelineHistoryOptions==="function")syncPipelineHistoryOptions();
  updatePipelineControls();
}
function unassignedUploads(){const used=new Set(Object.values(state.pipeline.bindings));return state.session.datasets.filter(d=>!used.has(d.id));}
function clearInspection(){state.pipeline.inspection=null;$("pipeline-ack").checked=false;$("pipeline-drift").replaceChildren(node("p","Check column and type changes after choosing the file roles.","muted"));updatePipelineControls();}
function renderBindings(){
  const p=state.pipeline;const root=$("pipeline-bindings");root.replaceChildren();
  for(const role of p.loaded.roles){
    const card=node("div",undefined,"pipeline-role");card.append(node("h4",`Saved role: ${role.file_hint}`));
    const select=node("select");select.setAttribute("aria-label",`Dataset for ${role.role_id}`);
    options(select,[["","Choose uploaded dataset"],...state.session.datasets.map(d=>[d.id,d.file_name])],p.bindings[role.role_id]);
    select.addEventListener("change",()=>{p.bindings[role.role_id]=select.value;clearInspection();renderBindings();});card.append(select);
    const dataset=state.session.datasets.find(d=>d.id===p.bindings[role.role_id]);
    if(dataset){
      const names=dataset.fields.map(f=>f.source);
      const missing=role.columns.filter(c=>!names.includes(c.name)||p.replacements[role.role_id]?.[c.name]);
      if(missing.length)card.append(node("p","Choose replacements for renamed headers. Missing required columns block loading.","warning"));
      for(const column of missing){
        const replacement=node("select");replacement.setAttribute("aria-label",`${role.role_id}: replacement for ${column.name}`);
        options(replacement,[["","No replacement"],...names.map(n=>[n,n])],p.replacements[role.role_id]?.[column.name]);
        replacement.addEventListener("change",()=>{p.replacements[role.role_id]||={};if(replacement.value)p.replacements[role.role_id][column.name]=replacement.value;else delete p.replacements[role.role_id][column.name];clearInspection();});
        const line=node("div",undefined,"column-replacement");line.append(node("span",column.name),replacement);card.append(line);
      }
    }
    root.append(card);
  }
  const ignored=$("pipeline-ignored");ignored.replaceChildren();
  for(const dataset of unassignedUploads()){
    const checkbox=node("input");checkbox.type="checkbox";checkbox.checked=p.ignored.has(dataset.id);
    checkbox.addEventListener("change",()=>{if(checkbox.checked)p.ignored.add(dataset.id);else p.ignored.delete(dataset.id);clearInspection();});
    const label=node("label",undefined,"review-check");label.append(checkbox,node("span",`Explicitly ignore unassigned file: ${dataset.file_name}`));ignored.append(label);
  }
}
function bindingRequest(inspect=false){
  const p=state.pipeline;
  const bindings=Object.fromEntries(Object.entries(p.bindings).filter(([,value])=>value));
  if(Object.keys(bindings).length!==p.loaded.roles.length)throw new Error("Choose an uploaded dataset for every saved role.");
  return {expected_version:p.loaded.version,bindings,column_replacements:p.replacements,
    ignored_datasets:unassignedUploads().filter(d=>inspect||p.ignored.has(d.id)).map(d=>d.id),
    confirmed_bindings:$("pipeline-ack").checked,acknowledged_drift:$("pipeline-ack").checked};
}
async function matchSelectedPipeline(){
  if(!state.pipeline.selected)throw new Error("Choose a saved pipeline first.");
  const data=await api(`/api/sessions/${state.session.session_id}/pipeline-match/${state.pipeline.selected}`);
  invalidate();state.pipeline.loaded=data.pipeline;state.pipeline.bindings=Object.fromEntries(data.matches.map(m=>[m.role_id,m.dataset_id||""]));
  state.pipeline.replacements={};state.pipeline.ignored=new Set();clearInspection();renderBindings();$("pipeline-bindings-panel").hidden=false;
  $("pipeline-name").value=data.pipeline.name;
  notice("File roles suggested from headers and value types. Review assignments and check input changes before applying the saved workflow.");
}
function renderDrift(data){
  state.pipeline.inspection=data;$("pipeline-ack").checked=false;
  const root=$("pipeline-drift");root.replaceChildren();
  if(!data.drift.length)root.append(node("p","No column or value-type changes detected. Review the file-role assignments.","muted"));
  else{
    const list=node("ul",undefined,"drift-list");
    for(const d of data.drift){const role=state.pipeline.loaded.roles.find(r=>r.role_id===d.role_id);let text=`${role.file_hint} · ${d.field}: ${d.message}`;
      if(d.new_field)text+=` → ${d.new_field}`;if(d.before)text+=` (${d.before.join(", ")} → ${d.after.join(", ")})`;
      if(d.suggested_replacements?.length)text+=` · suggested: ${d.suggested_replacements.join(", ")}`;
      list.append(node("li",text,d.blocking?"warning":"muted"));}root.append(list);
  }
  updatePipelineControls();
}
async function applySavedPipeline(){
  const p=state.pipeline;
  const data=await api(`/api/sessions/${state.session.session_id}/pipeline-apply/${p.loaded.id}`,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(bindingRequest())});
  const plan=data.merge_plan;
  if(plan.assembly === "append") {
    state.appendPlan=plan;state.mode="flat";$("workflow-mode").value="flat";
    const schema=plan.sources.find(s=>s.dataset_id===plan.main_dataset_id).schema;
    state.schema=schema;$("schema-editor").value=JSON.stringify(schema,null,2);
    state.mappings=plan.sources.flatMap(s=>s.mappings.map(m=>({...m,confirmed:true,candidates:[],reason:"Saved reviewed mapping"})));
    p.active=data.pipeline;invalidate();renderMappings();renderRecordIdentity();
    $("merge-workspace").hidden=true;$("flat-review").hidden=false;
    $("pipeline-bindings-panel").hidden=true;
    $("compare-database").value=data.destination.database;$("compare-collection").value=data.destination.collection;
    $("pipeline-active").textContent=`Loaded ${data.pipeline.name} (v${data.pipeline.version}); review before validation.`;
    renderPipelineVisibility();return;
  }
  state.appendPlan=null;
  const sources=new Map(plan.sources.map(s=>[s.dataset_id,s]));const relations=new Map(plan.relationships.map(r=>[r.dataset_id,r]));
  state.merge={main:plan.main_dataset_id,main_duplicate_policy:plan.main_duplicate_policy,resolutions:{},sources:state.session.merge_sources.map(s=>{
    const chosen=sources.get(s.dataset_id);return {...structuredClone(chosen||s),included:!!chosen,relation:relations.get(s.dataset_id)||null};})};
  p.active=data.pipeline;$("workflow-mode").value="merge";state.mode="merge";
  options($("merge-main"),state.session.datasets.map(d=>[d.id,d.file_name]),state.merge.main);$("main-duplicates").value=state.merge.main_duplicate_policy;
  invalidate();renderMergeSources();renderPipelineVisibility();$("pipeline-bindings-panel").hidden=true;
  $("pipeline-active").textContent=`Based on ${data.pipeline.name} (v${data.pipeline.version}). Review the loaded rules before validating.`;
  $("compare-database").value=data.destination.database;$("compare-collection").value=data.destination.collection;
  notice("Saved workflow loaded. Review the dataset rules and skipped columns, approve the review, and validate the new batch.");
}
async function saveCurrentPipeline(update=false){
  const payload={preview_id:state.result.preview_id,name:$("pipeline-name").value.trim(),destination:runDestination()};
  if(!payload.name)throw new Error("Enter a pipeline name.");
  if(update){payload.pipeline_id=state.pipeline.active.id;payload.expected_version=state.pipeline.active.version;}
  const data=await api(`/api/sessions/${state.session.session_id}/pipelines`,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(payload)});
  state.pipeline.active={id:data.id,name:data.name,version:data.version};invalidateComparison();await refreshPipelines(data.id);
  $("pipeline-active").textContent=`Saved ${data.name} (v${data.version}).`;
  if (state.result?.layout_report?.applied_to_preview) {
    const review=await api(`/api/sessions/${state.session.session_id}/compare`,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({preview_id:state.result.preview_id,destination:runDestination()})});
    showDatabaseReview(review);
  }
  notice("Pipeline saved. Future uploads can be matched to its dataset roles.");
}
function showDatabaseReview(data){
  if(data.physical_preview)showPreview(data.physical_preview);
  state.comparison=data;$("confirm-db-changes").checked=false;$("confirm-import").checked=false;$("database-review-panel").hidden=false;
  stats($("database-change-stats"),[["NEW",data.summary.new],["CHANGED",data.summary.changed],["UNCHANGED",data.summary.unchanged],["RELATIONSHIP REMOVALS",data.summary.relationship_removals]]);
  $("comparison-note").textContent=`${data.destination.database}.${data.destination.collection} · Review expires at ${new Date(data.expires_at).toLocaleTimeString()}. ${data.note} Up to 100 changed documents are shown; the download includes every result.`;
  const root=$("database-change-list");root.replaceChildren();
  for(const change of data.changes){
    const card=node("details",undefined,"change-card");card.append(node("summary",`${change.kind.toUpperCase()} · key ${change.key}`));
    for(const f of change.fields){
      const section=node("div");section.append(node("h4",f.path));
      const removed=f.removed_items?.length||0;if(removed||f.removed_relationship)section.append(node("p",removed?`${removed} related item(s) will be removed.`:"This related object will be removed.","removal-note"));
      section.append(node("pre",JSON.stringify({before_exists:f.before_exists,before:f.before,after_exists:f.after_exists,after:f.after},null,2)));card.append(section);
    }root.append(card);
  }
  if(!data.changes.length)root.append(node("p","No business-data changes. Import will skip these documents.","muted"));
  $("database-review-export").href=`/api/sessions/${state.session.session_id}/export/${state.result.preview_id}/database_review`;
  $("database-review-export").download="docify-database-review.json";
  $("destination").textContent=`Reviewed destination: ${data.destination.database}.${data.destination.collection}`;
  if(typeof renderDestinationValidation==="function")renderDestinationValidation(data.destination_validation);
  if(typeof renderUniqueValidation==="function")renderUniqueValidation(data.unique_validation);
  markOptimizedReview(data);
  showStageTimings($("database-review-panel"),data.timings_seconds);
  updateImport();
}
$("pipeline-list").addEventListener("change",()=>{state.pipeline.selected=$("pipeline-list").value;state.pipeline.loaded=null;state.pipeline.inspection=null;$("pipeline-bindings-panel").hidden=true;updatePipelineControls();});
$("pipeline-match").addEventListener("click",()=>busy(matchSelectedPipeline));
$("pipeline-inspect").addEventListener("click",()=>busy(async()=>{const p=state.pipeline;const data=await api(`/api/sessions/${state.session.session_id}/pipeline-inspect/${p.loaded.id}`,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(bindingRequest(true))});renderDrift(data);}));
$("pipeline-ack").addEventListener("change",updatePipelineControls);
$("pipeline-apply").addEventListener("click",()=>busy(applySavedPipeline));
$("pipeline-save").addEventListener("click",()=>busy(()=>saveCurrentPipeline(false)));
$("pipeline-update").addEventListener("click",()=>busy(()=>saveCurrentPipeline(true)));
for(const id of ["compare-database","compare-collection"])$(id).addEventListener("input",()=>{invalidateComparison();updateImport();});
$("compare-button").addEventListener("click",()=>busy(async()=>{invalidateComparison();const data=await api(`/api/sessions/${state.session.session_id}/compare`,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({preview_id:state.result.preview_id,destination:runDestination()})});showDatabaseReview(data);const checks=[data.destination_validation,data.unique_validation];const check=checks.find(c=>c?.status==="blocked")||checks.find(c=>c?.status==="unavailable");notice(check?.status==="blocked"?"Destination checks blocked this batch. Correct the source records and compare again before importing.":check?.status==="unavailable"?"Some destination checks are unavailable. Review the reason before choosing whether to continue unchecked.":`Database comparison: ${data.summary.new} new, ${data.summary.changed} changed, ${data.summary.unchanged} unchanged. Review the changes and destination checks before approving the import.`,check?.status==="blocked");}));
$("confirm-db-changes").addEventListener("change",updateImport);
fillDestinationDefaults();refreshPipelines().catch(error=>notice(error.message,true));

async function validateAppendPipeline(){
  if(state.mappings.some(m=>!m.confirmed))throw new Error("Confirm every mapping or explicit skip.");
  const plan=structuredClone(state.appendPlan), schema=JSON.parse($("schema-editor").value);
  plan.reviewed=true;
  plan.sources.forEach(s=>{s.schema=schema;s.mappings=state.mappings.filter(m=>m.dataset_id===s.dataset_id).map(({dataset_id,source,target,confirmed})=>({dataset_id,source,target,confirmed}));});
  const result=await api(`/api/sessions/${state.session.session_id}/merge-preview`,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(plan)});
  showPreview(result);notice("Saved identity and layout applied. Compare the destination before approving writes.");
}
