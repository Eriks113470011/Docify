"use strict";

function invalidateDestinationValidation(){
  $("confirm-unchecked-validation").checked=false;$("confirm-unchecked-validation-wrap").hidden=true;
  $("destination-validation-panel").hidden=true;
  $("validation-export").hidden=true;
}
function destinationValidationReady(){
  const check=state.comparison?.destination_validation;
  return !!check&&(check.can_import||(check.status==="unavailable"&&check.requires_unchecked_confirmation&&$("confirm-unchecked-validation").checked));
}
function renderDestinationValidation(check){
  invalidateDestinationValidation();$("destination-validation-panel").hidden=false;
  const root=$("validation-issues");root.replaceChildren();
  if(!check){$("validation-status").textContent="Destination validation review is missing; compare again using V0.6.";$("validation-stats").replaceChildren();$("validation-note").textContent="";return;}
  const names={passed:"Schema check passed",blocked:"Import blocked by destination rules",warning:"Destination is configured to warn about these violations",unavailable:"Destination rules could not be checked",no_validator:"No destination schema validator",not_enforced:"Validation is not enforced for these writes",no_writes:"No document writes planned"};
  $("validation-status").textContent=names[check.status]||check.status;
  $("validation-status").className=check.status==="blocked"?"validation-blocked":"validation-summary";
  stats($("validation-stats"),[["SCHEMA-CHECKED",check.checked],["BLOCKING DOCUMENTS",check.failed],["WARNINGS",check.warnings],["MODERATE SKIPS",check.skipped_existing]]);
  const source=check.rule_source==="new_collection"?"Rules Docify would install for the new collection":check.rule_source==="existing_collection"?"Existing destination rules":"Destination rules unavailable";
  $("validation-note").textContent=`${source} · ${check.validation_level||"unknown"} / ${check.validation_action||"unknown"}. ${check.note} ${check.unchanged_skipped} unchanged document(s) skipped.`;
  const total=check.issue_count??check.issues.length;
  if(total>check.issues.length)root.append(node("p",`Showing ${check.issues.length} of ${total} affected documents. The download includes every result.`,"muted"));
  for(const failure of check.issues){
    const card=node("article",undefined,"failure-card");
    card.append(node("h4",`Key ${failure.key}`),node("p",`${failure.source.file_name} · ${failure.source.location}`,"muted"));
    if(!failure.details_available)card.append(node("p","The full MongoDB schema did not match; a specific field explanation is unavailable.","muted"));
    for(const issue of failure.issues){
      card.append(node("p",`${issue.field} · Expected ${issue.expected}; reviewed value type ${issue.received_type}.`,"validation-issue"));
      if(issue.value_available)card.append(node("pre",JSON.stringify(issue.received_value,null,2)+(issue.value_truncated?" … (display truncated)":"")));
    }
    root.append(card);
  }
  $("confirm-unchecked-validation-wrap").hidden=!(check.status==="unavailable"&&check.requires_unchecked_confirmation);
  const link=$("validation-export");link.hidden=false;link.href=`/api/sessions/${state.session.session_id}/export/${state.result.preview_id}/destination_validation`;link.download="docify-destination-validation.json";
}
$("confirm-unchecked-validation").addEventListener("change",updateImport);
