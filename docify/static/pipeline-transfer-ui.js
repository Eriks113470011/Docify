"use strict";

state.pipelineTransfer={review:null};

function clearPipelineFileReview(){
  state.pipelineTransfer.review=null;$("pipeline-file-detail").hidden=true;$("pipeline-file-ack").checked=false;
  $("pipeline-file-summary").replaceChildren();$("pipeline-file-rules").textContent="";updatePipelineTransferControls();
}
function updatePipelineTransferControls(){
  const review=state.pipelineTransfer.review;
  $("pipeline-file-preview").disabled=state.busy||!$("pipeline-file").files.length;
  $("pipeline-file-save").disabled=state.busy||!review||Date.parse(review.expires_at)<=Date.now()||!$("pipeline-file-ack").checked||!$("pipeline-file-name").value.trim()||!$("pipeline-file-database").value.trim()||!$("pipeline-file-collection").value.trim();
  $("pipeline-file-discard").disabled=state.busy||!review;
}
function showPipelineFileReview(review){
  clearPipelineFileReview();state.pipelineTransfer.review=review;$("pipeline-file-detail").hidden=false;
  $("pipeline-file-name").value=review.definition.name;
  // A destination must be entered locally, rather than silently using the file's.
  $("pipeline-file-database").value="";$("pipeline-file-collection").value="";
  const original=review.definition.destination;
  $("pipeline-file-note").textContent=`${review.source_format==="bundle_v1"?"Portable bundle":"Retained snapshot"} from v${review.source_version}. ${review.checksum==="verified"?"Transfer checksum verified; this does not verify the author.":"Legacy snapshot has no transfer checksum."} File destination: ${original.database}.${original.collection}. Review expires at ${new Date(review.expires_at).toLocaleTimeString()}. ${review.note}`;
  const root=$("pipeline-file-summary");
  for(const role of review.roles){
    const card=node("article",undefined,"history-card");
    card.append(node("h4",`${role.main?"Main":"Related"} role ${role.role_id} · ${role.file_hint}`),node("p",`${role.format} · ${role.columns} source columns · ${role.mapped} mapped · ${role.skipped} skipped`,"muted"));
    if(role.relationship)card.append(node("p",`${role.relationship.cardinality==="many"?"Array":"Object"} at ${role.relationship.target} · foreign key ${role.relationship.foreign_key}${role.relationship.child_key?` · child key ${role.relationship.child_key}`:""}`,"muted"));
    root.append(card);
  }
  $("pipeline-file-rules").textContent=JSON.stringify(review.definition,null,2);
  const link=$("pipeline-file-export");link.href=`/api/pipeline-imports/${review.review_id}/export`;link.download="docify-reviewed-pipeline.bundle.json";
  updatePipelineTransferControls();
}
async function previewPipelineFile(){
  const file=$("pipeline-file").files[0];
  if(!file)throw new Error("Choose a Docify pipeline JSON file.");
  if(file.size>2*1024*1024)throw new Error("Pipeline files must be no larger than 2 MiB.");
  const old=state.pipelineTransfer.review?.review_id;clearPipelineFileReview();
  if(old)await api(`/api/pipeline-imports/${old}`,{method:"DELETE"});
  const form=new FormData();form.append("file",file);
  showPipelineFileReview(await api("/api/pipeline-imports/preview",{method:"POST",body:form}));
  notice("Pipeline file checked. Review its rules and enter a local destination before saving a new pipeline.");
}
async function savePipelineFile(){
  const review=state.pipelineTransfer.review;
  if(!review||Date.parse(review.expires_at)<=Date.now()){clearPipelineFileReview();throw new Error("Pipeline file review expired; preview the file again.");}
  if(!$("pipeline-file-ack").checked)throw new Error("Review the rules and destination, then confirm saving this new pipeline.");
  const payload={name:$("pipeline-file-name").value.trim(),destination:{database:$("pipeline-file-database").value.trim(),collection:$("pipeline-file-collection").value.trim()},fingerprint:review.fingerprint,confirm_rules:true};
  let data;
  try{data=await api(`/api/pipeline-imports/${review.review_id}/confirm`,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(payload)});}
  catch(error){if(error.status===409)clearPipelineFileReview();throw error;}
  clearPipelineFileReview();await refreshPipelines(data.pipeline.id);
  state.pipelineHistory.selected=data.pipeline.id;await loadPipelineVersions(1);
  notice(`${data.pipeline.name} saved as v1. ${data.message}`);
}
$("pipeline-file").addEventListener("change",()=>{
  const old=state.pipelineTransfer.review?.review_id;clearPipelineFileReview();
  if(old)api(`/api/pipeline-imports/${old}`,{method:"DELETE"}).catch(error=>notice(error.message,true));
});
$("pipeline-file-preview").addEventListener("click",()=>busy(previewPipelineFile));
$("pipeline-file-save").addEventListener("click",()=>busy(savePipelineFile));
$("pipeline-file-discard").addEventListener("click",()=>busy(async()=>{const id=state.pipelineTransfer.review?.review_id;clearPipelineFileReview();if(id)await api(`/api/pipeline-imports/${id}`,{method:"DELETE"});}));
$("pipeline-file-ack").addEventListener("change",updatePipelineTransferControls);
for(const id of ["pipeline-file-name","pipeline-file-database","pipeline-file-collection"])$(id).addEventListener("input",()=>{$("pipeline-file-ack").checked=false;updatePipelineTransferControls();});
updatePipelineTransferControls();
