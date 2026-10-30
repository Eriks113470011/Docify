"use strict";

function options(select, entries, value) {
  select.replaceChildren();
  for (const [key, label] of entries) { const option = node("option", label); option.value = key; select.append(option); }
  select.value = value || "";
}
function control(label, element) { const wrap = node("label", label); wrap.append(element); return wrap; }
function selectControl(label, entries, value, change) {
  const select = node("select"); select.setAttribute("aria-label", label); options(select, entries, value);
  select.addEventListener("change", () => { change(select.value); invalidate(); });
  return control(label, select);
}
function clearMergeResolutions() {
  if (state.merge) state.merge.resolutions = {};
  $("merge-conflicts-panel").hidden = true;
}
function initializeMerge(data) {
  state.merge = {main: data.merge_sources[0].dataset_id, main_duplicate_policy: "review", resolutions: {},
    sources: structuredClone(data.merge_sources).map(source => ({...source, included: true,
      mappings: source.mappings.map(m => ({...m, confirmed: !m.review_required && !!m.target})), relation: null}))};
  defaultsForRelationships();
  options($("merge-main"), data.datasets.map(d => [d.id, d.file_name]), state.merge.main);
  $("main-duplicates").value = "review";
  changeMode();
  if (typeof onPipelineAnalysis === "function") onPipelineAnalysis();
}
function defaultsForRelationships() {
  const main = state.merge.sources.find(s => s.dataset_id === state.merge.main);
  const key = main.schema.record_key || main.schema.fields.find(f => ["string", "integer"].includes(f.type))?.name;
  main.schema.record_key = key || null;
  for (const s of state.merge.sources) {
    if (s.dataset_id === state.merge.main) continue;
    const d = state.session.datasets.find(d => d.id === s.dataset_id);
    const fk = s.schema.fields.find(f => f.name === key)?.name || s.schema.fields.find(f => f.name.endsWith("_id"))?.name || s.schema.fields[0].name;
    const mapping = s.mappings.find(m => m.target === fk);
    const profile = d.fields.find(f => f.source === mapping?.source);
    const cardinality = profile && profile.unique_count === d.record_count ? "one" : "many";
    let target = d.file_name.replace(/\.[^.]+$/, "").replace(/([a-z])([A-Z])/g, "$1_$2").replace(/[^a-zA-Z0-9]+/g, "_").toLowerCase();
    if (!/^[a-z]/.test(target)) target = "related_" + target;
    if (target.includes("address")) target = "address";
    const childKey = s.schema.fields.find(f => f.name !== fk && (f.name === "id" || f.name.endsWith("_id")));
    s.relation = {dataset_id: s.dataset_id, foreign_key: fk, target: target.slice(0,64), cardinality,
      required: false, child_key: cardinality === "many" ? childKey?.name || null : null, duplicate_policy: "review"};
  }
}
function changeMode() {
  state.mode = $("workflow-mode").value;
  invalidate();
  $("flat-review").hidden = state.mode === "merge";
  $("merge-workspace").hidden = !state.session || state.mode !== "merge";
  $("unmatched-tab").hidden = state.mode !== "merge";
  if (state.merge && state.mode === "merge") renderMergeSources();
  if (typeof renderPipelineVisibility === "function") renderPipelineVisibility();
}
function renderMergeSources() {
  const container = $("merge-source-list"); container.replaceChildren();
  for (const source of state.merge.sources) {
    const dataset = state.session.datasets.find(d => d.id === source.dataset_id);
    const isMain = source.dataset_id === state.merge.main;
    const panel = node("section", undefined, "panel merge-source");
    const heading = node("div", undefined, "section-head"); heading.append(node("h3", dataset.file_name), node("span", isMain ? "MAIN DATASET" : "RELATED DATASET", "pill")); panel.append(heading);
    if (!isMain) {
      const include = node("input"); include.type = "checkbox"; include.checked = source.included;
      include.addEventListener("change", () => { source.included = include.checked; invalidate(); renderMergeSources(); });
      panel.append(control("Include this dataset ", include));
    }
    if (!isMain && !source.included) { panel.append(node("p", "This dataset is explicitly ignored. Its source rows will be counted in the preview.", "muted")); container.append(panel); continue; }
    const fields = source.schema.fields.map(f => [f.name, `${f.name} (${f.type})`]);
    const controls = node("div", undefined, "relationship-controls");
    if (isMain) {
      controls.append(selectControl("Main record key", fields.filter(([name]) => ["string","integer"].includes(source.schema.fields.find(f=>f.name===name).type)), source.schema.record_key,
        value => { source.schema.record_key = value; defaultsForRelationships(); renderMergeSources(); }));
    } else {
      const r = source.relation;
      controls.append(selectControl("Matching field", fields, r.foreign_key, value => { r.foreign_key = value; }));
      controls.append(selectControl("Relationship", [["one","One object per main record"],["many","Array of related records"]], r.cardinality,
        value => { r.cardinality = value; if(value === "one") r.child_key = null; renderMergeSources(); }));
      const target = node("input"); target.type = "text"; target.value = r.target; target.pattern = "[a-z][a-z0-9_]{0,63}"; target.setAttribute("aria-label", `Destination for ${dataset.file_name}`);
      target.addEventListener("input", () => { r.target = target.value; invalidate(); }); controls.append(control("Destination field", target));
      if (r.cardinality === "many") controls.append(selectControl("Child identity (optional)", [["","Compare complete records"],...fields.filter(([key])=>key!==r.foreign_key && ["string","integer"].includes(source.schema.fields.find(f=>f.name===key).type))], r.child_key,
        value => { r.child_key = value || null; }));
      controls.append(selectControl("Repeated related records", [["review","Review every repeated match"],["drop_exact","Remove exact duplicates; review differences"]], r.duplicate_policy, value => { r.duplicate_policy = value; }));
      const required = node("input"); required.type = "checkbox"; required.checked = r.required;
      required.addEventListener("change", () => { r.required = required.checked; invalidate(); }); controls.append(control("Relationship required ", required));
    }
    panel.append(controls);
    const grid = node("div", undefined, "merge-edit-grid");
    const mappingArea = node("div");
    const confirmAll = node("button", "Confirm suggested mappings", "button secondary"); confirmAll.type = "button";
    confirmAll.addEventListener("click", () => { source.mappings.forEach(m => {m.confirmed = !!m.target;}); invalidate(); renderMergeSources(); });
    mappingArea.append(confirmAll);
    const table = node("table", undefined, "mapping-table"); const head = node("thead"); const header = node("tr");
    ["Source field", "Target field", "Confirm"].forEach(s=>header.append(node("th",s))); head.append(header); table.append(head);
    const body = node("tbody");
    for (const m of source.mappings) {
      const row = node("tr"); const description = node("td"); description.append(node("strong",m.source));
      const profile = dataset.fields.find(f=>f.source===m.source);
      description.append(node("span",profile.inferred_type,"sample")); profile.warnings.forEach(w=>description.append(node("span",w,"warning")));
      const targetCell = node("td"); const target = node("select"); target.setAttribute("aria-label",`${dataset.file_name}: target for ${m.source}`);
      options(target, [["","— Skip field —"],...fields],m.target); targetCell.append(target);
      const confirmCell = node("td"); const confirm = node("input"); confirm.type = "checkbox"; confirm.checked = m.confirmed; confirm.disabled = !m.target; confirm.setAttribute("aria-label",`${dataset.file_name}: confirm ${m.source}`); confirmCell.append(confirm);
      target.addEventListener("change",()=>{m.target=target.value||null;m.confirmed=!!m.target;confirm.checked=m.confirmed;confirm.disabled=!m.target;invalidate();});
      confirm.addEventListener("change",()=>{m.confirmed=confirm.checked;invalidate();});
      row.append(description,targetCell,confirmCell); body.append(row);
    }
    table.append(body); mappingArea.append(table); grid.append(mappingArea);
    const editorArea = node("div"); const editor = node("textarea"); editor.className = "merge-schema"; editor.spellcheck=false; editor.value=JSON.stringify(source.schema,null,2); editor.setAttribute("aria-label",`Schema for ${dataset.file_name}`);
    editor.addEventListener("input",()=>{source.schemaText=editor.value;invalidate();});
    // Preserve unapplied edits when another control causes a re-render.
    if(source.schemaText!==undefined) editor.value=source.schemaText;
    const apply = node("button","Apply this schema & refresh matches","button secondary full"); apply.type="button";
    apply.addEventListener("click",()=>busy(async()=>{
      const schema=JSON.parse(editor.value);
      const data=await api(`/api/sessions/${state.session.session_id}/merge-suggest/${source.dataset_id}`,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(schema)});
      source.schema=schema;delete source.schemaText;source.mappings=data.mappings.map(m=>({...m,confirmed:!m.review_required&&!!m.target}));
      invalidate();renderMergeSources();notice("Schema applied. Review the refreshed mappings and relationship fields.");
    }));
    editorArea.append(node("h4","Dataset schema"),node("p","Edit field types, required values, bounds, and date formats. Apply edits before validation. Join keys and selected child IDs are always required.","muted"),editor,apply);grid.append(editorArea);panel.append(grid);container.append(panel);
  }
}
function mergePlan() {
  const used=state.merge.sources.filter(s=>s.included||s.dataset_id===state.merge.main);
  if(used.some(s=>s.schemaText!==undefined)) throw new Error("Apply each edited dataset schema before validating.");
  const sources=used.map(s=>({dataset_id:s.dataset_id,schema:structuredClone(s.schema),mappings:s.mappings.map(({dataset_id,source,target,confirmed})=>({dataset_id,source,target,confirmed}))}));
  const main=sources.find(s=>s.dataset_id===state.merge.main);
  const field=main.schema.fields.find(f=>f.name===main.schema.record_key);
  if(!field) throw new Error("Choose a main record key.");
  field.required=true;field.nullable=false;
  return {main_dataset_id:state.merge.main,sources,relationships:used.filter(s=>s.dataset_id!==state.merge.main).map(s=>s.relation),
    ignored_datasets:state.merge.sources.filter(s=>!s.included&&s.dataset_id!==state.merge.main).map(s=>s.dataset_id),
    main_duplicate_policy:state.merge.main_duplicate_policy,resolutions:Object.values(state.merge.resolutions),reviewed:true};
}
async function validateMerge() {
  const result=await api(`/api/sessions/${state.session.session_id}/merge-preview`,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(mergePlan())});
  showPreview(result);
  notice(`${result.summary.accepted} main documents ready; ${result.summary.unmatched} unmatched rows; ${result.summary.unresolved_conflicts} conflicts need review.`,!!result.summary.unresolved_conflicts);
  if(result.summary.unresolved_conflicts) $("merge-conflicts-panel").scrollIntoView({behavior:"smooth",block:"start"});
}
function renderMergeConflicts(conflicts) {
  $("merge-conflicts-panel").hidden=!conflicts.length;
  const root=$("merge-conflicts");root.replaceChildren();
  for(const c of conflicts){
    const card=node("article",undefined,"record-card");card.append(node("h4",`Key ${c.key} · ${c.target}`));
    const select=node("select");select.setAttribute("aria-label",`Resolve ${c.target} for ${c.key}`);
    options(select,[["","— Choose a resolution —"],...c.candidates.map((candidate,i)=>[candidate.source_id,`Keep record ${i+1}: ${candidate.source.file_name}, ${candidate.source.location}`]),["__reject__","Reject this main document"]],c.reject?"__reject__":c.selected_source_id);
    select.addEventListener("change",()=>{if(!select.value)delete state.merge.resolutions[c.conflict_id];else state.merge.resolutions[c.conflict_id]=select.value==="__reject__"?{conflict_id:c.conflict_id,reject:true}:{conflict_id:c.conflict_id,source_id:select.value};invalidate(false);notice("Resolution selected. Check the review approval and validate again.");});
    card.append(select);
    c.candidates.forEach((candidate,i)=>{const details=node("details");details.append(node("summary",`Record ${i+1}: ${candidate.source.file_name}, ${candidate.source.location}`),node("pre",JSON.stringify(candidate.document,null,2)));card.append(details);});root.append(card);
  }
}
$("workflow-mode").addEventListener("change",changeMode);
$("merge-main").addEventListener("change",()=>{if(!state.merge)return;state.merge.main=$("merge-main").value;defaultsForRelationships();invalidate();renderMergeSources();});
$("main-duplicates").addEventListener("change",()=>{state.merge.main_duplicate_policy=$("main-duplicates").value;invalidate();});
$("merge-demo").addEventListener("click",()=>busy(async()=>{await discard();$("workflow-mode").value="merge";loadAnalysis(await api("/api/merge-demo",{method:"POST"}));notice("Merge demo loaded: students + addresses + enrollments. Review the keys, relationship destinations, schemas, and mappings.");}));
