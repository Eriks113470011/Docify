"use strict";

function renderRecordIdentity() {
  const root = $("record-identity");
  root.replaceChildren();
  let schema;
  try { schema = JSON.parse($("schema-editor").value); } catch (_) { return; }
  const selected = new Set(schema.record_key_fields || (schema.record_key ? [schema.record_key] : []));
  root.append(node("h4", "Record identity"), node("p", "Select the field or combination that uniquely identifies one record. For stock quotes, choose ticker and date.", "muted"));
  for (const field of schema.fields.filter(f => ["string", "integer", "date"].includes(f.type))) {
    const box = node("input"); box.type = "checkbox"; box.checked = selected.has(field.name); box.value = field.name;
    box.setAttribute("aria-label", `Record key: ${field.name}`);
    const label = node("label", undefined, "review-check"); label.append(box, node("span", field.name)); root.append(label);
    box.addEventListener("change", () => {
      const names = [...root.querySelectorAll("input:checked")].map(el => el.value);
      if (names.length === 1 && schema.fields.find(f => f.name === names[0]).type === "date") {
        box.checked = !box.checked; notice("A date key must be combined with another field, such as ticker.", true); return;
      }
      schema.record_key = names.length > 1 ? "docify_key" : names[0] || null;
      if (names.length > 1) schema.record_key_fields = names; else delete schema.record_key_fields;
      schema.fields.forEach(f => { if (names.includes(f.name)) { f.required = true; f.nullable = false; } });
      state.schema = schema; $("schema-editor").value = JSON.stringify(schema, null, 2); invalidate();
      $("identity-note").textContent = identityNote(schema);
    });
  }
  const note = node("p", identityNote(schema), "snapshot-note"); note.id = "identity-note"; root.append(note);
}
function identityNote(schema) {
  return schema.record_key_fields?.length ? `Composite key: ${schema.record_key_fields.join(" + ")}. Docify generates a stable typed identifier and proposes a compound unique index.` : schema.record_key ? `Record key: ${schema.record_key}` : "Measure can look for a complete record identity, or choose key fields here before database comparison.";
}
function updateMeasuredControls() {
  if (!$("measure-layout")) return;
  $("measure-layout").disabled = state.busy || !state.health?.mongodb_configured || !state.result || !state.result.summary.accepted || !!state.result.summary.unresolved_conflicts;
}
function renderMeasuredControls(result) {
  if (result.source_schema) {
    $("schema-editor").value = JSON.stringify(result.source_schema, null, 2);
    renderRecordIdentity();
  }
  const schema = result.source_schema || JSON.parse($("schema-editor").value || "{}");
  if (!schema.fields) return;
  $("identity-warning").hidden = !result.identity_conflicts;
  $("identity-warning").textContent = `${result.identity_conflicts || 0} rows conflict under the chosen record key. Measure will revisit all ${result.summary.total} original source rows and look for a consistent composite identity before timing layouts.`;
  const saved = result.layout;
  const group = $("layout-group"); const old = [...group.selectedOptions].map(o => o.value);
  group.replaceChildren();
  const keys = schema.record_key_fields || [schema.record_key];
  for (const f of schema.fields.filter(f => ["string", "integer", "date"].includes(f.type))) {
    const option = node("option", f.name); option.value = f.name;
    option.selected = (saved?.group_fields || (old.length ? old : [keys[0] || schema.fields.find(f => ["string", "integer"].includes(f.type))?.name])).includes(f.name); group.append(option);
  }
  const update = $("layout-update"); const previous = saved?.update_field || update.value;
  options(update, [["", "Choose a mutable scalar field"], ...schema.fields.filter(f => !keys.includes(f.name) && ["number", "integer", "string", "boolean", "date"].includes(f.type)).map(f => [f.name, f.name])], previous);
  if (!update.value) update.value = schema.fields.find(f => !keys.includes(f.name) && f.type === "number")?.name || "";
  if (result.layout) {
    $("preview-note").textContent = `${result.summary.logical_records} logical records in this upload; ${result.summary.accepted} storage documents in the ${result.layout.layout} layout. ${result.layout.layout === "grouped" ? "Grouped imports preserve prior records outside this upload. " : ""}Review the physical documents and database changes before approval.`;
    stats($("result-stats"), [["SOURCE RECORDS", result.summary.total], ["LOGICAL RECORDS", result.summary.logical_records], ["STORAGE DOCUMENTS", result.summary.accepted], ["REJECTED", result.summary.rejected]]);
    $("confirm-import-label").textContent = `I approve the reviewed changes to ${result.summary.accepted} storage documents representing ${result.summary.logical_records} uploaded logical records.`;
  }
  showStageTimings($("exports"), result.timings_seconds);
  if (result.layout_report) showLayoutMeasurement(result.layout_report);
  updateMeasuredControls();
}
function showLayoutMeasurement(report) {
  const root = $("layout-result"); root.replaceChildren(); root.hidden = false;
  root.append(node("h4", `${report.applied_to_preview === false ? "Measured recommendation" : "Selected"}: ${report.selected.layout === "flat" ? "indexed records" : "records grouped by " + report.selected.group_fields.join(" + ")}`));
  if (report.identity_review?.changed) {
    const review = report.identity_review;
    root.append(node("p", `Record identity corrected: ${review.previous_fields.join(" + ") || "none"} → ${review.selected_fields.join(" + ")}. Rebuilt all ${review.source_records} source records; ${review.recovered_records} previously rejected records recovered. Review these identity fields before import.`, "snapshot-note"));
    if (state.identityAppliedReport !== report.sha256) {
      state.pipeline.active = null;
      $("pipeline-active").textContent = "Record identity changed. Save this reviewed workflow as a new pipeline before later reuse.";
      state.identityAppliedReport = report.sha256;
    }
  }
  root.append(node("p", `${report.logical_records} logical records measured; ${report.rejected_records || 0} rejected source records and ${report.exact_duplicates || 0} exact duplicates are reported separately.`, "muted"));
  root.append(node("p", (report.note ? report.note + " Choose the new destination, then run Measure again to apply this design." : null) || "The fastest measured eligible design has been applied to the preview. Review and compare it before approving destination writes."));
  const table = node("table"); const head = node("tr");
  ["Candidate", "Median cost (ms)", "Trial range (ms)", "Storage documents"].forEach(t => head.append(node("th", t))); table.append(head);
  for (const candidate of report.candidates) {
    const row = node("tr");
    [candidate.layout, candidate.eligible ? candidate.score_ms.toFixed(3) : candidate.reason,
      candidate.eligible ? `${candidate.minimum_ms.toFixed(3)}–${candidate.maximum_ms.toFixed(3)}` : "—",
      candidate.eligible ? candidate.storage_documents : "—"].forEach(v => row.append(node("td", String(v)))); table.append(row);
  }
  const scroll = node("div", undefined, "table-scroll"); scroll.append(table); root.append(scroll);
  root.append(node("p", report.scope, "footnote"));
  const link = node("a", "Download timings, operations, and selection evidence", "button secondary");
  link.href = `/api/sessions/${state.session.session_id}/layout-report`; root.append(link);
}
function showStageTimings(parent, timings) {
  parent.querySelector(".stage-timings")?.remove();
  if (!timings) return;
  const labels = {validation_seconds:"Conversion and preview validation", connection_seconds:"Connection / pooled ping", comparison_seconds:"Record comparison", destination_check_seconds:"Schema validation", unique_check_seconds:"Uniqueness checks", comparison_recheck_seconds:"Comparison recheck", destination_recheck_seconds:"Schema recheck", unique_recheck_seconds:"Uniqueness recheck", destination_setup_seconds:"Index and destination setup", write_preparation_seconds:"Write preparation", bulk_write_seconds:"Acknowledged write commands", journal_start_seconds:"Journal start", total_seconds:"Request total"};
  const details = node("details", undefined, "stage-timings"); details.append(node("summary", "Stage timings"));
  const table = node("table");
  for (const [key, value] of Object.entries(timings)) {
    const row = node("tr"); row.append(node("th", labels[key] || key), node("td", `${(value * 1000).toFixed(2)} ms`)); table.append(row);
  }
  details.append(table, node("p", "Request totals include overhead; individual phases are not a full end-to-end benchmark.", "footnote")); parent.append(details);
}
$("schema-editor").addEventListener("change", renderRecordIdentity);
$("measure-layout").addEventListener("click", () => busy(async () => {
  invalidateComparison(); $("confirm-import").checked = false;
  const request = {preview_id:state.result.preview_id, destination:runDestination(),
    group_fields:[...$("layout-group").selectedOptions].map(o => o.value), goal:$("layout-goal").value,
    update_field:$("layout-update").value || null, growth_factor:Number($("layout-growth").value),
    weights:Object.fromEntries(["lookup", "group_read", "summary", "update", "insert"].map(q => [q, Number($(`layout-weight-${q}`).value)])),
    confirm_temporary_writes:$("layout-temporary").checked};
  if (!request.confirm_temporary_writes) throw new Error("Confirm temporary benchmark writes and cleanup first.");
  const data = await api(`/api/sessions/${state.session.session_id}/select-layout`, {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(request)});
  if (data.preview) showPreview(data.preview);
  showLayoutMeasurement(data.report);
  notice(data.report.applied_to_preview ? "Measured layout selected. Review the preview, then compare the destination before import." : data.report.note);
}));
