"use strict";

state.pipelineHistory={selected:"",listing:null,snapshot:null,diff:null};

function clearPipelineVersion(){
  const p=state.pipelineHistory;p.snapshot=null;p.diff=null;
  $("pipeline-restore-ack").checked=false;$("pipeline-version-detail").hidden=true;
  $("pipeline-version-changes").replaceChildren();updatePipelineHistoryControls();
}
function syncPipelineHistoryOptions(){
  const p=state.pipelineHistory;
  if(!state.pipeline.list.some(item=>item.id===p.selected)){p.selected="";p.listing=null;clearPipelineVersion();}
  const current=state.pipeline.list.find(item=>item.id===p.selected);
  if(p.listing&&current&&p.listing.current_version!==current.version){p.listing=null;clearPipelineVersion();options($("pipeline-version-list"),[["","Refresh to load updated versions"]],"");}
  options($("pipeline-history-list"),[["","Choose a saved pipeline"],...state.pipeline.list.map(item=>[item.id,`${item.name} (current v${item.version})`])],p.selected);
  $("pipeline-history-note").textContent=state.pipeline.list.length?"Choose a pipeline to inspect its retained versions. Earlier rules overwritten before V0.7 cannot be recovered.":"No saved pipelines yet. Save a validated merge workflow to start its version history.";
  updatePipelineHistoryControls();
}
function updatePipelineHistoryControls(){
  const p=state.pipelineHistory;
  $("pipeline-versions-refresh").disabled=state.busy;
  $("pipeline-version-list").disabled=state.busy||!p.listing;
  $("pipeline-restore").disabled=state.busy||!p.snapshot||!p.listing||p.snapshot.version===p.listing.current_version||!$("pipeline-restore-ack").checked;
}
async function loadPipelineVersions(selectedVersion=null){
  const p=state.pipelineHistory;clearPipelineVersion();p.listing=null;
  options($("pipeline-version-list"),[["","Choose a retained version"]],"");
  if(!p.selected){updatePipelineHistoryControls();return;}
  const listing=await api(`/api/pipelines/${p.selected}/versions?limit=100`);
  p.listing=listing;
  options($("pipeline-version-list"),[["","Choose a retained version"],...listing.versions.map(v=>[String(v.version),`v${v.version}${v.is_current?" · current":""} · ${v.operation==="restored"?`restored from v${v.restored_from}`:v.operation==="legacy"?"retained legacy version":"saved"} · ${new Date(v.updated_at).toLocaleString()}`])],selectedVersion?String(selectedVersion):"");
  $("pipeline-history-note").textContent=`${listing.total} retained version(s); current v${listing.current_version}, earliest retained v${listing.earliest_version}. ${listing.note}`;
  updatePipelineHistoryControls();
  if(selectedVersion)await loadPipelineVersion();
}
function shortConfiguration(value){const text=JSON.stringify(value,null,2);return text.length>1600?text.slice(0,1600)+"\n… Display shortened; download the full comparison.":text;}
async function loadPipelineVersion(){
  const p=state.pipelineHistory;const version=$("pipeline-version-list").value;clearPipelineVersion();
  if(!version||!p.listing)return;
  const snapshot=await api(`/api/pipelines/${p.selected}/versions/${version}`);
  const diff=await api(`/api/pipelines/${p.selected}/diff?from_version=${version}&to_version=${p.listing.current_version}`);
  p.snapshot=snapshot;p.diff=diff;
  $("pipeline-version-detail").hidden=false;
  $("pipeline-version-heading").textContent=`${snapshot.name} · selected v${snapshot.version}`;
  $("pipeline-version-note").textContent=`Selected destination: ${snapshot.destination.database}.${snapshot.destination.collection}. ${snapshot.roles.length} source role(s). Comparing selected v${snapshot.version} → current v${p.listing.current_version}; ${diff.change_count} configuration change(s). ${diff.note}`;
  const root=$("pipeline-version-changes");
  if(!diff.change_count)root.append(node("p","These versions have the same saved configuration.","muted"));
  if(diff.change_count>diff.changes.length)root.append(node("p",`Showing ${diff.changes.length} of ${diff.change_count} changes. Download the full comparison for every change.`,"muted"));
  for(const change of diff.changes){
    const card=node("details",undefined,"change-card");card.append(node("summary",`${change.kind.toUpperCase()} · ${change.path}`));
    card.append(node("pre",shortConfiguration({selected_exists:change.before_exists,selected:change.before,current_exists:change.after_exists,current:change.after})));root.append(card);
  }
  const link=$("pipeline-version-export");link.href=`/api/pipelines/${p.selected}/versions/${version}/export`;link.download=`docify-pipeline-v${version}.json`;
  const bundle=$("pipeline-bundle-export");bundle.href=`/api/pipelines/${p.selected}/versions/${version}/bundle`;bundle.download=`docify-pipeline-v${version}.bundle.json`;
  const diffLink=$("pipeline-version-diff-export");diffLink.href=`/api/pipelines/${p.selected}/diff?from_version=${version}&to_version=${p.listing.current_version}&download=true`;diffLink.download="docify-pipeline-comparison.json";
  $("pipeline-restore-wrap").hidden=snapshot.version===p.listing.current_version;
  updatePipelineHistoryControls();
}
async function restorePipelineVersion(){
  const p=state.pipelineHistory;
  if(!p.snapshot||!p.listing||!$("pipeline-restore-ack").checked)throw new Error("Review this version's rules and destination, then confirm restoration.");
  let result;
  try{
    result=await api(`/api/pipelines/${p.selected}/versions/${p.snapshot.version}/restore`,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({expected_version:p.listing.current_version,confirm_restore:true})});
  }catch(error){clearPipelineVersion();throw error;}
  const restored=result.pipeline;
  if(state.pipeline.active?.id===restored.id||state.pipeline.loaded?.id===restored.id){
    invalidate();state.pipeline.active=null;state.pipeline.loaded=null;state.pipeline.inspection=null;
    $("pipeline-bindings-panel").hidden=true;$("pipeline-active").textContent="Pipeline rules changed. Match files and apply the restored version before validating again.";
  }
  await refreshPipelines(restored.id);await loadPipelineVersions(restored.version);
  notice(`Restored v${result.restored_from} as v${restored.version}. ${result.message}`);
}
$("pipeline-history-list").addEventListener("change",()=>busy(async()=>{state.pipelineHistory.selected=$("pipeline-history-list").value;await loadPipelineVersions();}));
$("pipeline-version-list").addEventListener("change",()=>busy(loadPipelineVersion));
$("pipeline-versions-refresh").addEventListener("click",()=>busy(async()=>{await refreshPipelines();await loadPipelineVersions();}));
$("pipeline-restore-ack").addEventListener("change",updatePipelineHistoryControls);
$("pipeline-restore").addEventListener("click",()=>busy(restorePipelineVersion));
syncPipelineHistoryOptions();
