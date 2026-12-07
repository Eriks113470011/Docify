"use strict";

function matchingControls() {
  const enhanced = $("matching-method").value === "enhanced";
  $("reference-wrap").hidden = !enhanced;
  $("reference-file").disabled = !enhanced || state.busy;
  $("matching-help").textContent = enhanced
    ? "Frozen model proposals use the first 20 rows of your sources and reference examples. Confirm each mapping; scores are not probabilities."
    : "Rule-based suggestions work without a model or reference data.";
}

function matchingOrigin(context) {
  if (!context) return;
  $("matching-origin").textContent = context.model_sha256
    ? `${context.method} · model ${context.model_sha256.slice(0, 12)} · threshold ${context.threshold} · first ${context.sample_rows} rows · reference: ${context.reference_file}. Confirm every proposed match.`
    : context.method === "saved-pipeline" ? "Mappings come from your saved, reviewed pipeline." : "Rule-based suggestions. Review the evidence and resolve ambiguous mappings.";
}

function mappingEvidence(mapping, cell) {
  const wasOpen = !!cell.querySelector("details")?.open;
  cell.replaceChildren();
  const score = node("span", Number.isFinite(mapping.score) ? `${Math.round(mapping.score * 100)}/100` : "Manual choice", `score${mapping.review_required ? " uncertain" : ""}`);
  cell.append(score);
  if (mapping.review_required && !mapping.confirmed) cell.append(node("span", "Review", "warning"));
  const details = node("details", undefined, "mapping-evidence");
  details.open = wasOpen;
  details.append(node("summary", "Evidence & alternatives"), node("p", mapping.reason || "Review this mapping."));
  const list = node("ul");
  for (const candidate of mapping.candidates || []) {
    const row = node("li", `${candidate.target}: ${Math.round(candidate.score * 100)}/100`);
    const signals = [["name", candidate.name_similarity], ["tokens", candidate.token_overlap], ["type", candidate.type_compatibility], ["values", candidate.value_pattern]]
      .filter(([, value]) => Number.isFinite(value)).map(([name, value]) => `${name} ${value.toFixed(2)}`);
    row.append(node("span", signals.length ? signals.join(" · ") : candidate.reason || "Learned score; not a probability", "sample"));
    list.append(row);
  }
  details.append(list);
  cell.append(details);
}

function trackWorkspaceOperation(sessionId, operation) {
  $("operation-progress").hidden = false;
  $("progress-stage").textContent = "Connecting to MongoDB";
  $("progress-detail").textContent = "Waiting for the server…";
  $("progress-bar").removeAttribute("value");
  $("progress-bar").hidden = false;
  let polling = false;
  async function poll() {
    if (polling) return;
    polling = true;
    try {
      const data = await api(`/api/sessions/${sessionId}/progress`);
      if (data.status === "idle") return;
      if (!(operation === "select-layout" && data.operation === "comparison") && data.operation !== (operation === "compare" ? "comparison" : operation === "select-layout" ? "layout-selection" : "import")) return;
      $("progress-stage").textContent = `${data.stage}${data.status === "completed" ? " — complete" : data.status === "needs_attention" ? " — review the outcome" : data.status === "failed" ? " — stopped" : ""}`;
      $("progress-detail").textContent = `${data.elapsed_seconds.toFixed(1)} seconds elapsed${Number.isFinite(data.total) ? ` · ${data.completed || 0} of ${data.total} documents processed` : ""}${data.chunks_total ? ` · chunk ${data.chunk || 0} of ${data.chunks_total}` : ""}`;
      if (data.total > 0) { $("progress-bar").max = data.total; $("progress-bar").value = data.completed || 0; }
      else $("progress-bar").removeAttribute("value");
      if (data.status === "completed") {
        $("progress-stage").textContent = operation === "import" ? "Import completed" : "Comparison finished — review the results";
        $("progress-bar").max = 1; $("progress-bar").value = 1;
      }
      $("progress-bar").hidden = !["running", "completed"].includes(data.status);
    } catch (_) {
      $("progress-detail").textContent = "Progress is unavailable. Keep the page open; check import history and compare the database before retrying an interrupted write.";
    } finally { polling = false; }
  }
  const timer = setInterval(poll, 750);
  return async succeeded => {
    clearInterval(timer); await poll();
    if (!succeeded) {
      $("progress-stage").textContent = "Request did not complete successfully";
      $("progress-detail").textContent = "Read the message above. For an interrupted write, inspect history and compare the database before retrying; the request error alone does not establish its outcome.";
      $("progress-bar").removeAttribute("value");
      $("progress-bar").hidden = true;
    }
  };
}

async function checkMongoConnection() {
  $("connection-check").disabled = true;
  $("connection").textContent = "Checking MongoDB…";
  try {
    const data = await api("/api/connection");
    $("connection").textContent = data.connected ? "MongoDB reachable" : data.configured ? "MongoDB unreachable" : "Preview mode";
    $("connection").title = `${data.message} Checked ${new Date(data.checked_at).toLocaleTimeString()}`;
    if (!data.connected && data.configured) notice(data.message, true);
  } catch (_) { $("connection").textContent = "Connection check unavailable"; }
  finally { $("connection-check").disabled = state.busy; }
}

$("matching-method").addEventListener("change", matchingControls);
$("connection-check").addEventListener("click", checkMongoConnection);
matchingControls();

function showImportReport(report) {
  const root = $("import-summary"); root.replaceChildren(); root.hidden = false;
  root.append(node("h4", report.complete ? "Import completed" : report.acknowledgement_uncertain ? "Write outcome needs verification" : "Import needs attention"));
  const counts = node("div", undefined, "stats");
  if (report.counts_known === false) {
    root.append(node("p", "Final totals are unknown. Do not repeat the write until you have compared the current database state.", "warning"));
    const known = report.acknowledged_before_uncertainty;
    if (known) root.append(node("p", `Earlier acknowledged chunks: ${known.inserted} inserted, ${known.modified} modified. This does not establish the outcome of the interrupted chunk.`));
  } else {
    stats(counts, [["INSERTED", (report.inserted || 0) + (report.upserted || 0)], ["MODIFIED", report.modified || 0], ["UNCHANGED", report.unchanged || 0], ["KNOWN REJECTIONS", report.failed_total || 0]]);
    root.append(counts);
  }
  if (report.message) root.append(node("p", report.message));
  if (report.chunks_total) root.append(node("p", `${report.chunks_completed} of ${report.chunks_total} write chunks acknowledged.`, "muted"));
  const compare = node("button", "Compare current database state", "button secondary");
  compare.type = "button"; compare.addEventListener("click", () => $("compare-button").click()); root.append(compare);
}

const designOperations = [
  ["lookup", "Record lookup"], ["parent_read", "Main + related read"], ["related_read", "Related-record read"],
  ["summary", "Summary / aggregation"], ["update", "Update"], ["insert", "Insert"]
];
const designLayouts = [["references", "Separate collections"], ["embed-main", "Embed in main"], ["embed-related", "Embed in related"]];

function designInput(id, label, value = "") {
  const input = node("input");
  input.type = "number"; input.min = "0"; input.step = "any"; input.id = id; input.value = value;
  input.setAttribute("aria-label", label);
  return input;
}

for (const [key, label] of designOperations) {
  const wrap = node("label", label);
  wrap.append(designInput(`weight-${key}`, `${label} frequency`, "1"));
  $("design-weights").append(wrap);
}
const designHead = node("tr");
for (const label of ["Layout", ...designOperations.map(([, label]) => `${label} ms`), "Max document KiB", "Max children", "Storage MiB"])
  designHead.append(node("th", label));
$("design-cost-head").append(designHead);
for (const [layout, label] of designLayouts) {
  const row = node("tr"); row.append(node("th", label));
  for (const [key, operation] of designOperations) {
    const cell = node("td"); cell.append(designInput(`cost-${layout}-${key}`, `${label}: ${operation} milliseconds`)); row.append(cell);
  }
  for (const [key, caption] of [["document", "maximum document KiB"], ["children", "maximum children"], ["storage", "storage MiB"]]) {
    const cell = node("td"), input = designInput(`${key}-${layout}`, `${label}: ${caption}`);
    if (key === "children") { input.step = "1"; input.disabled = layout === "references"; }
    cell.append(input); row.append(cell);
  }
  $("design-cost-body").append(row);
}

function optionalDesignNumber(id, factor = 1) {
  const text = $(id).value.trim();
  if (!text) return null;
  const value = Number(text) * factor;
  if (!Number.isFinite(value) || value < 0) throw new Error("Supply finite, nonnegative layout costs and sizes.");
  return value;
}

$("design-form").addEventListener("input", () => { $("design-result").hidden = true; });
$("design-form").addEventListener("submit", event => {
  event.preventDefault();
  busy(async () => {
    const weights = Object.fromEntries(designOperations.map(([key]) => [key, optionalDesignNumber(`weight-${key}`) ?? 0]));
    const candidates = designLayouts.map(([layout]) => ({
      layout, evidence: $("design-evidence").value,
      operation_ms: Object.fromEntries(designOperations.map(([key]) => [key, optionalDesignNumber(`cost-${layout}-${key}`)]).filter(([, value]) => value !== null)),
      document_bytes: optionalDesignNumber(`document-${layout}`, 1024),
      maximum_children: layout === "references" ? null : optionalDesignNumber(`children-${layout}`),
      storage_bytes: optionalDesignNumber(`storage-${layout}`, 1024 * 1024)
    }));
    for (const candidate of candidates) for (const key of ["document_bytes", "storage_bytes"]) if (candidate[key] !== null) candidate[key] = Math.ceil(candidate[key]);
    const data = await api("/api/design-advice", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({weights, candidates, equivalent_operations_confirmed: $("design-equivalent").checked})});
    const root = $("design-result"); root.replaceChildren(); root.hidden = false;
    const preferred = data.preferred.map(layout => designLayouts.find(([key]) => key === layout)[1]);
    root.append(node("h3", preferred.length ? `${preferred.length > 1 ? "Equal supplied costs" : "Lowest supplied weighted cost"}: ${preferred.join(", ")}` : "More evidence is needed before recommending a layout"));
    for (const candidate of data.candidates) {
      const card = node("article", undefined, "record-card");
      card.append(node("h4", candidate.label), node("p", `${candidate.evidence === "measurement" ? "Supplied measurement" : "Supplied estimate"} · ${candidate.weighted_ms === null ? "Cost incomplete" : `${candidate.weighted_ms.toFixed(3)} ms weighted cost`}${candidate.storage_bytes === null ? "" : ` · ${(candidate.storage_bytes / 1048576).toFixed(2)} MiB storage`}`));
      card.append(node("p", candidate.reasons.join(" "), "muted"));
      if (candidate.weighted_ms !== null) {
        const list = node("ul");
        for (const [key, label] of designOperations) list.append(node("li", `${label}: ${candidate.contributions_ms[key].toFixed(3)} ms of the weighted total`));
        card.append(list);
      }
      root.append(card);
    }
    root.append(node("p", data.note, "muted"), node("p", data.scope, "footnote"));
  });
});
