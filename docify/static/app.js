"use strict";
const $ = (id) => document.getElementById(id);
const state = {session: null, schema: null, mappings: [], result: null, health: null, busy: false, mode: "flat", merge: null, comparison: null};
const node = (tag, text, className) => { const el = document.createElement(tag); if (text !== undefined) el.textContent = text; if (className) el.className = className; return el; };
function notice(message, error = false) { $("notice").textContent = message; $("notice").className = error ? "error" : ""; $("notice").hidden = false; }
async function api(path, options = {}) {
  const operation = path.match(/^\/api\/sessions\/([a-f0-9]+)\/(compare|import|select-layout)$/);
  const stop = operation && typeof trackWorkspaceOperation === "function" ? trackWorkspaceOperation(operation[1], operation[2]) : null;
  let succeeded = false;
  try {
    const response = await fetch(path, options);
    const data = await response.json();
    if (!response.ok) { const error = new Error(typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail || data)); error.status = response.status; throw error; }
    succeeded = true;
    return data;
  } finally { if (stop) await stop(succeeded); }
}
async function busy(task) { if (state.busy) return; state.busy = true; const controls=Array.from(document.querySelectorAll("button,input,select,textarea")).map(el=>({el,disabled:el.disabled})); controls.forEach(({el})=>el.disabled=true); try { await task(); } catch (error) { notice(error.message, true); $("notice").scrollIntoView({behavior:"smooth",block:"center"}); } finally { state.busy=false; controls.forEach(({el,disabled})=>el.disabled=disabled); updateImport(); if(typeof matchingControls === "function")matchingControls(); } }
function invalidate(resetMerge = true) { if(typeof invalidateComparison === "function") invalidateComparison(); if(typeof resetPreviewBrowser === "function") resetPreviewBrowser(); state.result = null; $("preview").hidden = true; $("approved").checked = false; $("confirm-import").checked = false; if(resetMerge && typeof clearMergeResolutions === "function") clearMergeResolutions(); updateImport(); }
function stats(container, entries) { container.replaceChildren(...entries.map(([label, value]) => { const el = node("div", undefined, "stat"); el.append(node("span", label), node("strong", String(value))); return el; })); }
async function discard() { if (state.session) await api(`/api/sessions/${state.session.session_id}`, {method: "DELETE"}); state.session = null; state.mappings = []; invalidate(); $("review").hidden = true; }
function loadAnalysis(data) { state.appendPlan = null; state.session = data; state.schema = data.schema; state.mappings = data.mappings.map(m => ({...m, confirmed: !m.review_required && !!m.target})); $("schema-editor").value = JSON.stringify(data.schema, null, 2); matchingOrigin(data.matching); invalidate(); $("review").hidden = false; stats($("source-stats"), [["SOURCE FILES", data.datasets.length], ["SOURCE RECORDS", data.datasets.reduce((sum,d) => sum+d.record_count,0)], ["SOURCE FIELDS", data.mappings.length], ["NEED REVIEW", data.mappings.filter(m => m.review_required).length]]); renderMappings(); initializeMerge(data); renderRecordIdentity(); notice("Sources analyzed. Review the proposed schema and mappings before validation."); $("review").scrollIntoView({behavior:"smooth", block:"start"}); }
function renderMappings() {
  const root = $("mapping-list"); root.replaceChildren();
  for (const dataset of state.session.datasets) {
    const heading = node("div", undefined, "source-heading"); heading.append(node("strong", dataset.file_name), node("span", `${dataset.record_count} records · ${dataset.format.toUpperCase()}`)); root.append(heading);
    const table = node("table", undefined, "mapping-table"); const head = node("thead"); const hrow = node("tr"); ["Source field", "Target field", "Score", "Confirm"].forEach(t => hrow.append(node("th", t))); head.append(hrow); table.append(head); const body = node("tbody");
    for (const mapping of state.mappings.filter(m => m.dataset_id === dataset.id)) {
      const profile = dataset.fields.find(p => p.source === mapping.source);
      const row = node("tr"); const source = node("td"); source.append(node("strong", mapping.source, "source-name")); source.append(node("span", `${profile.inferred_type} · ${profile.missing_count} missing`, "sample")); source.append(node("span", profile.samples.map(s => typeof s === "string" ? s : JSON.stringify(s)).join(" / ").slice(0,110), "sample")); profile.warnings.forEach(w => source.append(node("span",w,"warning"))); row.append(source);
      const target = node("td"); const select = node("select"); select.setAttribute("aria-label", `Target for ${dataset.file_name}: ${mapping.source}`); const skip = node("option", "— Skip field —"); skip.value = ""; select.append(skip);
      state.schema.fields.forEach(f => {const option = node("option", f.name); option.value=f.name; select.append(option);}); select.value = mapping.target || ""; target.append(select);
      const scoreCell = node("td"); mappingEvidence(mapping, scoreCell);
      const confirmCell = node("td"); const confirm = node("input"); confirm.type="checkbox"; confirm.checked=mapping.confirmed; confirm.setAttribute("aria-label",`Confirm mapping or skip for ${mapping.source}`); confirmCell.append(confirm);
      select.addEventListener("change",()=>{mapping.target=select.value||null; mapping.confirmed=true; confirm.checked=true; mapping.score=mapping.candidates.find(c=>c.target===mapping.target)?.score??null; mapping.reason=mapping.target?"Target selected by you; candidate scores below describe the original evidence.":"Field explicitly skipped."; mappingEvidence(mapping,scoreCell); invalidate(); countReview();});
      confirm.addEventListener("change",()=>{mapping.confirmed=confirm.checked; mappingEvidence(mapping,scoreCell); invalidate(); countReview();});
      row.append(target,scoreCell,confirmCell); body.append(row);
    } table.append(body); root.append(table);
  } countReview();
}
function countReview() { const count=state.mappings.filter(m=>!m.confirmed).length; $("review-count").textContent = count ? `${count} TO CONFIRM` : "MATCHES REVIEWED"; $("review-count").className = count ? "pill" : "pill green"; }
function updateImport() {
  const reviewed = state.comparison && state.comparison.preview_id === state.result?.preview_id && Date.parse(state.comparison.expires_at) > Date.now();
  const needsReview = !!state.result;
  const optimized = typeof optimizedReviewReady === "function" && optimizedReviewReady();
  const validationReady=typeof destinationValidationReady==="function"&&destinationValidationReady();
  const indexesReady=typeof uniqueValidationReady==="function"&&uniqueValidationReady();
  $("import-button").disabled = state.busy || !state.health?.mongodb_configured || !state.result || !state.schema?.record_key || (!optimized && !$("confirm-import").checked) || state.result.summary.accepted===0 || !!state.result.summary.unresolved_conflicts || (needsReview && (!reviewed || (!optimized && !$("confirm-db-changes").checked)||!validationReady||!indexesReady));
  if(typeof renderOptimizedImport === "function") renderOptimizedImport(optimized, validationReady && indexesReady);
  if(typeof updatePipelineControls === "function") updatePipelineControls();
  if(typeof updateMeasuredControls === "function") updateMeasuredControls();
  if(typeof updatePreviewBrowserControls === "function") updatePreviewBrowserControls();
}
function renderResults(kind="accepted") {
  if(typeof browsePreviewRecords==="function")return browsePreviewRecords(kind);
  document.querySelectorAll("[data-tab]").forEach(tab=>tab.setAttribute("aria-selected",String(tab.dataset.tab===kind)));
  const root=$("results"); root.setAttribute("aria-labelledby", `${kind}-tab`); root.replaceChildren();
  if(kind==="validator") {root.append(node("pre",JSON.stringify(state.result.validator,null,2))); return;}
  const records=state.result[kind]; if(!records.length){root.append(node("p",`No ${kind} records.`,"empty")); return;}
  records.forEach(entry=>{const card=node("article",undefined,"record-card");const meta=node("div",undefined,"record-meta");meta.append(node("span",entry.source.file_name),node("span",entry.source.location));card.append(meta);
    if(kind==="accepted") {card.append(node("pre",JSON.stringify(entry.document,null,2)));const details=node("details");details.append(node("summary","Original values & conversion decisions"),node("pre",JSON.stringify({original:entry.original,transformations:entry.transformations},null,2)));card.append(details);}
    else if(kind==="rejected"){const list=node("ul",undefined,"error-list");entry.errors.forEach(e=>list.append(node("li",`${e.field}: ${e.message}`)));card.append(list,node("pre",JSON.stringify(entry.original,null,2)));}
    else if(kind==="unmatched") {card.append(node("p",`Key ${entry.key}: ${entry.reason}`,"warning"),node("pre",JSON.stringify(entry.document,null,2)));}
    else {card.append(node("p",`Key ${entry.key} already appeared at ${entry.first_source.file_name}, ${entry.first_source.location}.`,"muted"));}
    root.append(card);
  });
}
function showPreview(result) {if(typeof invalidateComparison === "function")invalidateComparison();state.result=result;if(result.schema)state.schema=result.schema;$("preview").hidden=false;$("confirm-import").checked=false;$("import-result").hidden=true;$("import-summary").hidden=true;stats($("result-stats"),[["TOTAL RECORDS",result.summary.total],["ACCEPTED",result.summary.accepted],["REJECTED",result.summary.rejected],["EXACT DUPLICATES",result.summary.duplicates]]);if(result.mode==="merge"){stats($("result-stats"),[["SOURCE ROWS",result.summary.total],["MAIN DOCUMENTS",result.summary.accepted],["REJECTED ITEMS",result.summary.rejected],["ATTACHED ROWS",result.summary.attached_records],["UNMATCHED",result.summary.unmatched],["UNRESOLVED CONFLICTS",result.summary.unresolved_conflicts]]);renderMergeConflicts(result.conflicts);$("preview-note").textContent="Browse all preview entries with search, primary-source filters and pages. Rejected items include source rows and assembled main documents; counts do not sum to source rows. Resolve all conflicts before importing.";}else{$("preview-note").textContent="Browse all preview entries with search, filters and pages. Flat mode keeps the first valid record for a repeated key and rejects differing copies.";}$("confirm-import-label").textContent=`I approve writing all ${result.summary.accepted} accepted documents in this preview.`;renderResults();const exports=$("exports");exports.replaceChildren();for(const [kind,label] of [["documents","Download documents"],["rejected","Rejected records"],["audit","Full audit"],["schema","Target schema"],["validator","MongoDB validator"]]){const a=node("a",label,"button secondary");a.href=`/api/sessions/${state.session.session_id}/export/${result.preview_id}/${kind}`;a.download=`docify-${kind}.json`;exports.append(a);}if(result.mode==="merge"){for(const [kind,label] of [["unmatched","Unmatched records"],["conflicts","Conflict report"],["merge_plan","Merge plan"]]){const a=node("a",label,"button secondary");a.href=`/api/sessions/${state.session.session_id}/export/${result.preview_id}/${kind}`;exports.append(a);}}renderMeasuredControls(result);updateImport();$("preview").scrollIntoView({behavior:"smooth",block:"start"});}
$("files").addEventListener("change",()=>{$("file-list").replaceChildren(...Array.from($("files").files).map(f=>node("span",`${f.name} · ${(f.size/1024).toFixed(0)} KiB`)));});
$("upload-form").addEventListener("submit",event=>{event.preventDefault();busy(async()=>{if(!$("files").files.length)throw new Error("Choose at least one file first.");const form=new FormData();Array.from($("files").files).forEach(f=>form.append("files",f));if($("schema-file").files[0])form.append("target_schema",await $("schema-file").files[0].text());form.append("matching_method",$("matching-method").value);if($("matching-method").value==="enhanced"){if(!$("schema-file").files[0]||!$("reference-file").files[0])throw new Error("Enhanced matching needs a target schema and a separate reference file.");form.append("reference",$("reference-file").files[0]);}await discard();notice("Reading and profiling your sources…");loadAnalysis(await api("/api/analyze",{method:"POST",body:form}));});});
$("discard").addEventListener("click",()=>busy(async()=>{await discard();notice("Session discarded. Add new sources to begin again.");}));
$("schema-editor").addEventListener("input",invalidate);
$("resuggest").addEventListener("click",()=>busy(async()=>{const schema=JSON.parse($("schema-editor").value);const data=await api(`/api/sessions/${state.session.session_id}/suggest`,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(schema)});matchingOrigin(data.matching||{method:"rules"});state.schema=schema;state.mappings=data.mappings.map(m=>({...m,confirmed:!m.review_required&&!!m.target}));invalidate();renderMappings();renderRecordIdentity();notice("Schema applied. Review the refreshed matches and confirm uncertain fields.");}));
$("validate").addEventListener("click",()=>busy(async()=>{if(!$("approved").checked)throw new Error("Review the schema, mappings, and relationships, then check the approval box.");if(state.mode==="merge"){await validateMerge();return;}if(state.appendPlan){await validateAppendPipeline();return;}if(state.mappings.some(m=>!m.confirmed))throw new Error("Confirm each mapping or explicit skip before validating.");const schema=JSON.parse($("schema-editor").value);const plan={schema,reviewed:true,mappings:state.mappings.map(({dataset_id,source,target,confirmed})=>({dataset_id,source,target,confirmed}))};const result=await api(`/api/sessions/${state.session.session_id}/preview`,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(plan)});state.schema=schema;showPreview(result);notice(`${result.summary.accepted} documents passed validation; ${result.summary.rejected} rejected; ${result.summary.duplicates} exact duplicates skipped.`);}));
document.querySelectorAll("[data-tab]").forEach(tab=>{tab.addEventListener("click",()=>renderResults(tab.dataset.tab));tab.addEventListener("keydown",e=>{if(!["ArrowLeft","ArrowRight","Home","End"].includes(e.key))return;e.preventDefault();const tabs=Array.from(document.querySelectorAll("[data-tab]"));const index=e.key==="Home"?0:e.key==="End"?tabs.length-1:(tabs.indexOf(tab)+(e.key==="ArrowRight"?1:-1)+tabs.length)%tabs.length;tabs[index].focus();renderResults(tabs[index].dataset.tab);});});
$("confirm-import").addEventListener("change",updateImport);
$("import-button").addEventListener("click",()=>busy(async()=>{
  let importRunId=null;
  try {
    const optimized=optimizedReviewReady();
    const payload={preview_id:state.result.preview_id,batch_size:500,confirm_write:optimized||$("confirm-import").checked,confirm_unchecked_validation:$("confirm-unchecked-validation").checked,confirm_unchecked_indexes:$("confirm-unchecked-indexes").checked};
    if(state.comparison){payload.comparison_id=state.comparison.comparison_id;payload.confirm_changes=optimized||$("confirm-db-changes").checked;}
    const report=await api(`/api/sessions/${state.session.session_id}/import`,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(payload)});
    importRunId=report.run_id;showImportReport(report);showStageTimings($("import-summary"),report.timings_seconds);
    $("import-result").textContent=JSON.stringify(report,null,2);$("import-result").hidden=false;$("confirm-import").checked=false;
    state.comparison=null;$("confirm-db-changes").checked=false;
    notice(report.history_warning|| (report.complete?"MongoDB acknowledged the import. Compare again to verify the new state.":"Some writes failed or have uncertain acknowledgement. Open the history entry for details, then compare again."),!report.complete||!!report.history_warning);
  } catch(error) {if(typeof invalidateComparison === "function")invalidateComparison();throw error;}
  finally{if(typeof refreshHistoryAfterImport === "function")await refreshHistoryAfterImport(importRunId);}
}));
document.addEventListener("DOMContentLoaded", () => { api("/api/health").then(data=>{state.health=data;document.querySelectorAll(".app-version").forEach(el=>el.textContent=data.version);const enhanced=$("matching-method").querySelector('[value="enhanced"]');enhanced.disabled=!data.enhanced_matching_configured;enhanced.textContent=data.enhanced_matching_configured?"Enhanced matching — frozen TF-IDF model":"Enhanced matching — configure a model first";if(data.mongodb_configured)checkMongoConnection();if(typeof fillDestinationDefaults === "function")fillDestinationDefaults();$("connection").textContent=data.mongodb_configured?"MongoDB configured":"Preview mode";$("destination").textContent=`${data.destination.database}.${data.destination.collection} · ${data.mongodb_configured?"MongoDB URI configured on the server":"Set MONGODB_URI in .env or your terminal, then restart Docify to enable imports"}`;updateImport();}).catch(error=>notice(error.message,true)); }, {once:true});
