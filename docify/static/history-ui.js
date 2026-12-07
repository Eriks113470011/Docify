"use strict";

state.history={imports:[],nextOffset:null,selected:null};

function historyTime(value){return value?new Date(value).toLocaleString():"Still running";}
function historyStatus(value){return ({completed:"Completed",partial:"Partially completed",failed:"Failed",blocked:"Blocked before writes",uncertain:"Outcome uncertain",interrupted:"Interrupted — compare again",running:"Running"})[value]||value;}
function historyPipeline(run){return run.pipeline?`${run.pipeline.name} (v${run.pipeline.version})`:"Unsaved workflow";}
function historyCounts(run){
  const counts=run.counts||{};
  if(["interrupted","running"].includes(run.status)||counts.known===false)return "Final write counts unavailable";
  const prefix=run.status==="uncertain"?"Reported counts; acknowledgement uncertain: ":"";
  return prefix+`${(counts.inserted||0)+(counts.upserted||0)} inserted · ${counts.modified||0} modified · ${counts.unchanged||0} unchanged · ${counts.failed||0} rejected · ${counts.concurrent_conflicts||0} concurrent conflicts`;
}
function renderHistory(){
  const root=$("history-list");root.replaceChildren();
  if(!state.history.imports.length)root.append(node("p","No imports recorded yet. Approved import attempts will appear here.","empty"));
  for(const run of state.history.imports){
    const card=node("article",undefined,"history-card");
    const button=node("button",`${historyStatus(run.status)} · ${historyTime(run.started_at)}`,"button secondary");button.type="button";
    button.addEventListener("click",()=>busy(()=>loadHistoryRun(run.run_id)));
    card.append(button,node("p",`${run.destination.database}.${run.destination.collection} · ${historyPipeline(run)}`,"muted"),node("p",historyCounts(run)));
    root.append(card);
  }
  $("history-more").hidden=state.history.nextOffset===null;
}
async function refreshHistory(append=false){
  const offset=append?state.history.nextOffset:0;
  if(offset===null)return;
  const data=await api(`/api/imports?limit=50&offset=${offset}`);
  state.history.imports=append?[...state.history.imports,...data.imports]:data.imports;
  state.history.nextOffset=data.next_offset;renderHistory();
  $("history-note").textContent=`Showing ${state.history.imports.length} of ${data.total} recorded imports.`;
}
function showHistoryRun(run){
  state.history.selected=run.run_id;$("history-detail").hidden=false;
  $("history-detail-title").textContent=`${historyStatus(run.status)} · ${historyTime(run.started_at)}`;
  const rules=$("history-pipeline-version");
  rules.hidden=!(typeof run.pipeline?.id==="string"&&/^[a-f0-9]{32}$/.test(run.pipeline.id)&&Number.isInteger(run.pipeline.version)&&run.pipeline.version>0);
  if(!rules.hidden){rules.href=`/api/pipelines/${run.pipeline.id}/versions/${run.pipeline.version}/export`;rules.download=`docify-pipeline-v${run.pipeline.version}.json`;}
  let text=`${run.destination.database}.${run.destination.collection} · ${historyPipeline(run)}. ${run.report.message||""}`;
  if(run.destination_validation){const check=run.destination_validation;text+=` Destination check: ${check.status}; ${check.checked} checked, ${check.failed} blocking, ${check.warnings} warning(s).`;if(run.unchecked_validation_confirmed)text+=" Import was explicitly approved with destination validation unchecked.";}
  if(run.unique_validation){const check=run.unique_validation;text+=` Unique-index check: ${check.status}; ${check.checked_indexes} index(es) checked, ${check.conflicts} conflict(s).`;if(run.unchecked_indexes_confirmed)text+=" Import was explicitly approved with unique indexes unchecked.";}
  if(["uncertain","interrupted"].includes(run.status))text+=" Some writes may have succeeded. Compare with MongoDB before retrying.";
  if(run.report.acknowledged_before_uncertainty){const known=run.report.acknowledged_before_uncertainty;text+=` Earlier acknowledged chunks: ${known.inserted} inserted and ${known.modified} modified; the interrupted chunk remains unknown.`;}
  if(run.matching?.model_sha256)text+=` Proposal method: ${run.matching.method}; model ${run.matching.model_sha256.slice(0,12)}; threshold ${run.matching.threshold}.`;
  if(run.status==="running")text+=" Refresh after the import finishes.";
  $("history-detail-note").textContent=text;
  const unknown=["interrupted","running"].includes(run.status)||run.counts.known===false;
  const c=run.counts;
  stats($("history-detail-stats"),[["INSERTED",unknown?"Unknown":(c.inserted||0)+(c.upserted||0)],["MODIFIED",unknown?"Unknown":c.modified||0],["UNCHANGED",unknown?"Unknown":c.unchanged||0],["KNOWN REJECTIONS",c.failed||0],["CONCURRENT CONFLICTS",unknown?"Unknown":c.concurrent_conflicts||0]]);
  showStageTimings($("history-detail"),run.report.timings_seconds);
  const root=$("history-failures");root.replaceChildren();
  if((c.failed||0)>run.sample_limit)root.append(node("p",`Showing the first ${run.sample_limit} rejected records. Download includes every known rejection.`,"muted"));
  for(const failure of run.report.failed||[]){
    const card=node("article",undefined,"failure-card");
    card.append(node("h4",`Key ${failure.key??"unavailable"} · MongoDB code ${failure.code??"unavailable"}`),node("p",`${failure.source.file_name} · ${failure.source.location}`,"muted"),node("p",failure.message));
    if(!failure.issues?.length)card.append(node("p","Detailed field rules were not supplied or could not be interpreted. Inspect the destination validator and indexes.","muted"));
    for(const issue of failure.issues||[]){
      card.append(node("p",`${issue.field} · Expected ${issue.expected}; received type ${issue.received_type}.`,"validation-issue"));
      if(issue.value_available)card.append(node("pre",JSON.stringify(issue.received_value,null,2)+(issue.value_truncated?" … (display truncated)":"")));
    }
    root.append(card);
  }
  if(!(c.failed||0))root.append(node("p","No individually rejected writes were recorded. This does not resolve uncertain acknowledgements or identify concurrent conflicts.","muted"));
  const link=$("history-failed-export");link.hidden=!(c.failed||0);link.href=`/api/imports/${run.run_id}/failed`;link.download=`docify-failed-${run.run_id}.json`;
}
async function loadHistoryRun(runId){showHistoryRun(await api(`/api/imports/${runId}`));$("history-detail").scrollIntoView({behavior:"smooth",block:"start"});}
async function refreshHistoryAfterImport(runId){
  try{await refreshHistory();if(runId)await loadHistoryRun(runId);}
  catch(error){$("history-note").textContent=`History could not be refreshed: ${error.message}`;}
}
$("history-refresh").addEventListener("click",()=>busy(async()=>{await refreshHistory();if(state.history.selected)await loadHistoryRun(state.history.selected);}));
$("history-more").addEventListener("click",()=>busy(()=>refreshHistory(true)));
refreshHistory().catch(error=>{$("history-note").textContent=`History is unavailable: ${error.message}`;});
