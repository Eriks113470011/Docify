"use strict";

state.previewBrowser={previewId:null,kind:"accepted",offset:0,limit:25,filters:{q:"",source_id:"",error_field:"",error_code:""},page:null,loading:false,dirty:false,sequence:0};

function resetPreviewBrowser(){
  const p=state.previewBrowser;p.sequence++;
  Object.assign(p,{previewId:null,kind:"accepted",offset:0,limit:25,filters:{q:"",source_id:"",error_field:"",error_code:""},page:null,loading:false,dirty:false});
  $("preview-browse-controls").hidden=true;$("preview-filter-export").hidden=true;
}
function previewForm(){
  const p=state.previewBrowser;
  $("preview-query").value=p.filters.q;$("preview-source").value=p.filters.source_id;
  $("preview-error-field").value=p.filters.error_field;$("preview-error-code").value=p.filters.error_code;
  $("preview-page-size").value=String(p.limit);
}
function updatePreviewBrowserControls(){
  const p=state.previewBrowser;const disabled=state.busy||p.loading;
  for(const id of ["preview-query","preview-source","preview-error-field","preview-error-code","preview-page-size","preview-filter-apply"])$(id).disabled=disabled;
  $("preview-page-previous").disabled=disabled||p.dirty||!p.page||p.page.previous_offset===null;
  $("preview-page-next").disabled=disabled||p.dirty||!p.page||p.page.next_offset===null;
  $("preview-filter-clear").disabled=disabled||!p.dirty&&!Object.values(p.filters).some(Boolean);
  $("preview-filter-export").hidden=disabled||p.dirty||!p.page;
  $("preview-filter-hint").textContent=p.dirty?"Apply filters to update the displayed results.":"";
}
function previewRecordCard(entry,kind){
  const card=node("article",undefined,"record-card");const meta=node("div",undefined,"record-meta");
  meta.append(node("span",entry.source?.file_name||"Unknown source"),node("span",entry.source?.location||""));card.append(meta);
  if(kind==="accepted"){
    card.append(node("pre",JSON.stringify(entry.document,null,2)));
    const details=node("details");details.append(node("summary","Original values & conversion decisions"),node("pre",JSON.stringify({original:entry.original,transformations:entry.transformations},null,2)));card.append(details);
  }else if(kind==="rejected"){
    const list=node("ul",undefined,"error-list");for(const error of entry.errors||[])list.append(node("li",`${error.field} · ${error.code||"unknown"}: ${error.message}`));
    card.append(list,node("pre",JSON.stringify(entry.original,null,2)));
    if(entry.document){const details=node("details");details.append(node("summary","Partially assembled document"),node("pre",JSON.stringify(entry.document,null,2)));card.append(details);}
  }else if(kind==="unmatched"){
    card.append(node("p",`Key ${entry.key}: ${entry.reason}`,"warning"),node("pre",JSON.stringify(entry.document,null,2)));
  }else card.append(node("p",`Key ${entry.key} already appeared at ${entry.first_source?.file_name||"an earlier source"}, ${entry.first_source?.location||""}.`,"muted"));
  return card;
}
function renderPreviewPage(data,url){
  const p=state.previewBrowser;p.page=data;p.offset=data.offset;
  options($("preview-source"),[["","All primary sources"],...data.facets.sources.map(s=>[s.id,`${s.file_name} [${s.id}] (${s.count})`])],p.filters.source_id);
  options($("preview-error-field"),[["","All error fields"],...data.facets.error_fields.map(f=>[f.value,`${f.value} (${f.count})`])],p.filters.error_field);
  options($("preview-error-code"),[["","All error codes"],...data.facets.error_codes.map(c=>[c.value,`${c.value} (${c.count})`])],p.filters.error_code);
  previewForm();
  const root=$("results");root.replaceChildren(...data.records.map(entry=>previewRecordCard(entry,p.kind)));
  if(!data.records.length)root.append(node("p",`No ${p.kind} items match these filters.`,"empty"));
  const first=data.records.length?data.offset+1:0;const last=data.offset+data.records.length;
  $("preview-page-status").textContent=`Showing ${first}–${last} of ${data.matched_count} matching ${p.kind} items (${data.category_total} total).`;
  $("preview-import-scope").textContent=`Import batch: all ${data.import_accepted_count} accepted documents in this validated preview, regardless of view filters.`;
  const link=$("preview-filter-export");link.href=url+"&download=true";link.download=`docify-${p.kind}-filtered.json`;
}
async function browsePreviewRecords(kind="accepted"){
  const p=state.previewBrowser;const result=state.result;const sessionId=state.session?.session_id;
  if(!result||!sessionId)return;
  if(p.previewId!==result.preview_id){resetPreviewBrowser();p.previewId=result.preview_id;}
  if(p.kind!==kind){p.filters={q:"",source_id:"",error_field:"",error_code:""};p.offset=0;p.dirty=false;}
  p.kind=kind;
  document.querySelectorAll("[data-tab]").forEach(tab=>tab.setAttribute("aria-selected",String(tab.dataset.tab===kind)));
  const root=$("results");root.setAttribute("aria-labelledby",`${kind}-tab`);
  $("preview-browse-controls").hidden=kind==="validator";$("preview-error-filters").hidden=kind!=="rejected";
  const sequence=++p.sequence;const previewId=result.preview_id;
  if(kind==="validator"){p.page=null;p.loading=false;root.replaceChildren(node("pre",JSON.stringify(result.validator,null,2)));return;}
  p.page=null;p.loading=true;p.dirty=false;previewForm();updatePreviewBrowserControls();
  root.replaceChildren(node("p","Loading preview items…","muted"));$("preview-page-status").textContent="Loading…";
  const params=new URLSearchParams({kind,...p.filters,offset:String(p.offset),limit:String(p.limit)});
  const url=`/api/sessions/${sessionId}/previews/${previewId}/records?${params}`;
  const current=()=>p.sequence===sequence&&state.result?.preview_id===previewId&&state.session?.session_id===sessionId;
  try{const data=await api(url);if(current())renderPreviewPage(data,url);}
  catch(error){if(current()){root.replaceChildren(node("p",error.message,"empty"));$("preview-page-status").textContent="Preview page unavailable. Validate again if this session or preview expired.";}}
  finally{if(current()){p.loading=false;updatePreviewBrowserControls();}}
}
async function applyPreviewFilters(){
  const p=state.previewBrowser;if(!state.result||p.kind==="validator")return;
  p.filters={q:$("preview-query").value.trim(),source_id:$("preview-source").value,error_field:p.kind==="rejected"?$("preview-error-field").value:"",error_code:p.kind==="rejected"?$("preview-error-code").value:""};
  p.limit=Number($("preview-page-size").value)||25;p.offset=0;
  await browsePreviewRecords(p.kind);
}
for(const id of ["preview-query","preview-source","preview-error-field","preview-error-code"]){
  $(id).addEventListener(id==="preview-query"?"input":"change",()=>{state.previewBrowser.dirty=true;updatePreviewBrowserControls();});
}
$("preview-query").addEventListener("keydown",event=>{if(event.key==="Enter"){event.preventDefault();applyPreviewFilters();}});
$("preview-filter-apply").addEventListener("click",applyPreviewFilters);
$("preview-page-size").addEventListener("change",applyPreviewFilters);
$("preview-filter-clear").addEventListener("click",()=>{const p=state.previewBrowser;p.filters={q:"",source_id:"",error_field:"",error_code:""};p.offset=0;p.dirty=false;browsePreviewRecords(p.kind);});
for(const [id,key]of [["preview-page-previous","previous_offset"],["preview-page-next","next_offset"]])$(id).addEventListener("click",()=>{const p=state.previewBrowser;if(!p.loading&&!p.dirty&&p.page?.[key]!==null&&p.page?.[key]!==undefined){p.offset=p.page[key];browsePreviewRecords(p.kind);}});
$("preview-browser-demo").addEventListener("click",()=>busy(async()=>{await discard();$("workflow-mode").value="flat";loadAnalysis(await api("/api/preview-browser-demo",{method:"POST"}));notice("Large preview demo loaded. Review the mappings, approve and validate: expect 150 accepted, 4 rejected and 1 exact duplicate.");}));
