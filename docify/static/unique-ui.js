"use strict";

function invalidateUniqueValidation(){
  $("confirm-unchecked-indexes").checked=false;
  $("confirm-unchecked-indexes-wrap").hidden=true;
  $("unique-validation-panel").hidden=true;
  $("unique-export").hidden=true;
}
function uniqueValidationReady(){
  const check=state.comparison?.unique_validation;
  return !!check&&(check.can_import||(check.status==="unavailable"&&check.requires_unchecked_confirmation&&$("confirm-unchecked-indexes").checked));
}
function renderUniqueValidation(check){
  invalidateUniqueValidation();$("unique-validation-panel").hidden=false;
  const root=$("unique-issues");root.replaceChildren();
  $("unique-stats").replaceChildren();$("unique-note").textContent="";
  if(!check){$("unique-status").textContent="Unique-index review is missing; compare again using V0.6.";return;}
  const names={passed:"Unique-index check passed",blocked:"Unique-index conflicts block this import",unavailable:"Some unique-index rules could not be checked",no_writes:"No document writes planned"};
  $("unique-status").textContent=names[check.status]||check.status;
  $("unique-status").className=check.status==="blocked"?"validation-blocked":"validation-summary";
  stats($("unique-stats"),[["INDEXES CHECKED",check.checked_indexes],["PLANNED DOCUMENTS",check.planned_documents],["CONFLICTS",check.conflicts],["UNCHECKED INDEXES",check.unchecked_indexes.length]]);
  $("unique-note").textContent=check.note;
  const total=check.issue_count??check.issues.length;
  if(total>check.issues.length)root.append(node("p",`Showing ${check.issues.length} of ${total} conflicts. The download includes every result.`,"muted"));
  for(const issue of check.issues){
    const card=node("article",undefined,"failure-card");
    card.append(node("h4",`${issue.index} · ${issue.fields.join(", ")}`));
    if(issue.source)card.append(node("p",`Key ${issue.key} · ${issue.source.file_name} · ${issue.source.location}`,"muted"));
    card.append(node("p",issue.message));root.append(card);
  }
  for(const item of check.unchecked_indexes)root.append(node("p",`${item.index}: ${item.reason}`,"muted"));
  $("confirm-unchecked-indexes-wrap").hidden=!(check.status==="unavailable"&&check.requires_unchecked_confirmation);
  const link=$("unique-export");link.hidden=false;link.href=`/api/sessions/${state.session.session_id}/export/${state.result.preview_id}/unique_validation`;link.download="docify-unique-index-check.json";
}
$("confirm-unchecked-indexes").addEventListener("change",updateImport);
