# Docify application guide

Detailed behavior of the local review and import application in V1.11.0. Start with the [README](../README.md) for installation and the [benchmark results](BENCHMARK_RESULTS.md) for research measurements.

## Review and import


1. Upload your sources. Optionally provide a target schema; enhanced matching also requires a configured frozen model and a separate target reference file.
2. Review target schemas, each mapping or explicit skip, and the main dataset/relationships. Confirm the review and validate documents.
3. Resolve or explicitly reject merge conflicts and validate again until no conflicts remain.
4. Choose the database and collection, then **Compare with MongoDB**. This reads relevant fields and destination constraints without creating a collection or index; a proposed record-key index can require checking the full collection.
5. Review new/changed/unchanged counts, before/after values, relationship removals and both destination checks. Fix blocking violations/conflicts; explicitly acknowledge each unavailable check if choosing to continue unchecked. Download the reports if needed.
6. Approve both the database changes and the MongoDB write, then import.
7. Open **Import history** to inspect the outcome, known rejection details and downloads. Compare again before another attempt.

Reviewed imports insert new records, conditionally update changed records and skip unchanged business data, including metadata rewrites. Unrelated database fields are preserved. Missing optional scalar fields are omitted from updates. Merge arrays replace their configured relationship snapshots, including empty arrays; a missing optional related object unsets its configured destination field. Upload complete related-file exports for the main keys in that run. Main documents absent from a batch are never deleted.

Reviews expire after ten minutes. Revalidating or changing the workflow clears the comparison. Before document writes, Docify checks the reviewed preview, saved pipeline version, destination validation policy and relevant destination values again. Unique inserts and expected-value updates guard later races. Batches are not a transaction: some writes can succeed while others fail. Existing collection validators are preserved; approved writes into a new collection install the generated validator and unique record-key index. The account needs the relevant read/write, index and collection permissions.

The interface requires comparison for both workflows. The legacy flat API path without a comparison token retains upsert behavior for compatibility.

## Matching methods and evidence

The default method uses rule evidence and requires no installed model. Open **Matching options** before uploading to choose enhanced matching. The server must have `DOCIFY_MATCHING_MODEL` set to an existing checksum-valid portable TF-IDF or measurement JSON model. Supply a Docify target schema and a separate reference file whose columns exactly match the target fields. Reference examples contribute matching evidence only and never become source records or destination writes.

Enhanced matching uses up to the first 20 rows from each side, bounded to 160 characters per matching cell and 25,000 candidate pairs across the session. It does not fit weights, vocabularies or thresholds. The selected model and reference identity stay fixed for the session. An incompatible/corrupt/missing model or mismatched reference produces an explicit error; the application does not silently fall back to another method. If the target field names change, upload compatible reference examples again. Target aliases remain separate rule hints, not extra learned-model inputs.

Every learned proposal remains unconfirmed, including abstentions. Confirm the intended mapping or explicitly confirm skipping that field before validation. **Evidence & alternatives** shows the candidate scores and available rule signals. A score is not a calibrated probability. Selecting another target updates or clears its displayed score; the previous target's score is not reused for a manual choice. Audit/history metadata identifies the proposal method, model checksum, threshold and reference identity. It does not retain model coefficients or reference records in history. Saved pipelines retain reviewed mappings, not a model or reference dataset. Relationship suggestions and merge assembly remain explicit rule/review workflows.

## Bounded processing and outcome recovery

The browser now uses the existing batched native uniqueness engine. MongoDB checks the entire incoming candidate set for duplicates before writes, including values in different eventual write chunks. Destination conflict queries group at most 50 unchanged predicates per command. Schema checks already use bounded commands. Approved browser imports send at most 500 document writes per command and retain one overall import-history entry. Checks and guarded writes still enforce the same supported index semantics, stale-review rules and explicit acknowledgements.

The application accepts up to 25,000 planned writes, matching its existing source-record allowance. The 14 MiB command, 64 MiB full-update-image and 30-second check budgets remain in force. Global duplicate grouping must fit its command budget; exceeding a budget yields **unavailable**, never a fabricated pass. Wide/large documents can therefore require a smaller import even below 25,000 records. This is bounded in-memory processing, not streaming ingestion, resumable jobs or a transaction.

A progress panel reports comparison/import stages, elapsed time and acknowledged write chunks. The page must remain open; progress snapshots and active sessions remain process-local. Import history is the durable outcome record. After a network or acknowledgement failure, Docify retains earlier acknowledged counts, marks final totals uncertain and never automatically retries the interrupted write. Use **Compare current database state** with the same preview, or upload the original sources again after a session expires. Check the destination and approve a new review before retrying.

**Check MongoDB** performs a read-only ping and shows its timestamp in the status tooltip. A configured URI is not a live connection; a successful ping also does not prove destination read/write permissions or schema/index compatibility.

## Optional layout comparison

Use **Optional layout comparison for a new collection** to compare separate collections and two embedding directions. Enter operation frequencies and either estimates or separately measured milliseconds for equivalent operations on each layout. Enter projected maximum document size and, for embeddings, maximum child count including growth; optional storage figures are shown independently.

The comparison normalizes frequencies and sums frequency × operation cost. It reports each operation's contribution so an infrequent expensive aggregation is visible. Missing positive-weight costs, unknown growth bounds or an unconfirmed equivalence statement prevent a recommendation. Candidates exceeding the conservative 80% document-size budget or 10,000-child policy are excluded. Equal supplied costs remain tied.

This is an advisory comparison of supplied evidence, not an automatic database optimizer or a new benchmark result. It does not inspect or modify MongoDB, select import mappings, create indexes, migrate a collection, or prove a production speedup. The historical school-workload planner remains separate and unchanged.

## Saved pipelines and later batches


After validating your merged documents, enter a pipeline name and select **Save validated workflow as new**. A definition stores schemas, mappings, conversion rules, duplicate policies, direct relationships, dataset-role signatures and destination names. Uploaded rows, samples, the MongoDB URI and per-run conflict choices are not saved. **Save new version** increments the current version and retains the previous definition. Open **Pipeline versions** to compare or restore retained rules.

For a later batch, upload its source files, choose the saved pipeline and select **Match uploaded files**. Review the role assignments, choose **Check column and type changes**, acknowledge the changes, and **Apply saved workflow**. Review and validate the loaded rules, then compare the new, changed and unchanged database records before approving the import. Repeating an unchanged, reviewed batch attempts zero document writes.

Role matching uses headers and observed type names instead of filenames or upload order. Assignments require review. Missing required mapped columns block loading until explicitly replaced. Added columns start skipped; optional missing columns and changed observed types require review. The saved conversion rules still apply. Every unassigned upload must be explicitly ignored.

## Searchable record previews


Accepted, Rejected, Exact duplicates and Unmatched tabs now browse the complete stored category with 25/50/100-item pages, literal text search and primary-source filters. Rejected entries add field/code diagnostics, with both filters matching the same issue. Facet counts describe the whole category and count entries once per field/code. Download every matching entry, including original values/provenance, independently of the visible page.

**These are view filters. Comparison and import still use the entire validated accepted batch.** The browser and write acknowledgment explicitly display that full count. Browsing neither changes documents nor consumes approvals, and hiding a blocking record does not bypass destination checks. Source filtering uses the entry's primary source; text search also covers its nested original values and issue text.

Filters operate on in-memory stored previews; this is not streaming ingestion or a higher batch/record limit. Conflict resolution and database/history report sampling remain unchanged. See [UPGRADE-v0.9.md](../UPGRADE-v0.9.md) for historical examples, the import-scope check, exact search semantics and API parameters. Historical example API endpoints require `DOCIFY_ENABLE_DEMOS=1`; normal application startup disables them.

## Pipeline version history


**Save new version** now retains the prior configuration instead of overwriting it. Open **Pipeline versions** to inspect schemas, mappings, conversion rules, relationships, source-role signatures and destinations. Compare any retained version with the current one, download the selected rules or full comparison, and restore an earlier configuration as a new version. Restoring v1 after v2 creates v3 and keeps both earlier snapshots.

Restoration changes saved rules and destination names; it does not write or undo MongoDB documents. Affected database reviews/exports are invalidated, and the restored current workflow must be matched to files, applied, reviewed, validated and compared before importing. Import-history details link to the retained pipeline rules used for that attempt. Viewing/restoring versions works without an upload session or MongoDB connection.

New snapshots live in local SQLite, with atomic version increments, expected-version checks and checksums for accidental snapshot corruption. The application appends versions and never rewrites prior snapshot rows. Existing JSON pipelines are read without rewriting their files; their current definition is retained on the first subsequent save/restore. Versions overwritten before V0.7 cannot be recovered. Checksums are not an externally signed/tamper-proof audit mechanism.

Limits: 100 pipelines, 100 retained snapshots per pipeline, 2 MiB per snapshot and 100 displayed diff paths. Full downloads retain every reported change. Stable role/field lists have individual changes when their identifiers and order match; reordered/resized lists are shown as whole changed values. New saves fail at the limit without pruning history. See [UPGRADE-v0.7.md](../UPGRADE-v0.7.md) for the v1 → v2 → v3 restoration walkthrough and API routes.

## Portable pipeline files


Open a retained version in **Pipeline versions** and choose **Download portable pipeline**. In the receiving installation, use **Transfer pipelines** to preview the JSON, inspect its rules and source-role signatures, enter a local name/database/collection, acknowledge the review, and save a separate pipeline at v1. The source pipeline and its history are preserved. Existing V0.7 rule snapshots are accepted too, with an explicit no-transfer-checksum label.

Portable bundles contain configuration rather than source records, runtime MongoDB credentials or local identity/history. They use a versioned format and SHA-256 accidental-change check; the checksum does not authenticate the author. Strict JSON/model and header/relationship checks run with zero source rows. File hints never open paths or URLs. Past approvals, ignored-upload references and record-specific conflict decisions are reset.

File review and configuration copying require neither upload sessions nor MongoDB. After saving, match source files to the new pipeline, review/validate and compare before approved document writes. A transfer does not grant MongoDB write approval or automatically apply a workflow. The receiving environment supplies its own connection settings.

Files and normalized definitions are limited to 2 MiB. Five pending reviews are kept in memory for ten minutes each; the oldest is evicted when another is added. Successful confirmation consumes the review so replay cannot create extra copies. Failed storage transactions leave no partial copy and can be retried. See [UPGRADE-v0.8.md](../UPGRADE-v0.8.md) for transfer/copy/reuse acceptance steps and API contracts.

## Destination schema checks


Comparison sends complete planned post-images to MongoDB for read-only schema matching. Existing fields preserved by an update, Docify metadata, generated IDs for inserts, relationship replacements and configured unsets are included. Only new/changed documents are checked; unchanged documents receive no writes and are not revalidated.

The check uses MongoDB's own `$jsonSchema` matcher through database-level `$documents` aggregation. It does not create temporary collections, insert test records, modify validators, or use `$out`/`$merge`. It requires a server supporting these operations (MongoDB 6.0+) and permission to inspect collection rules and run the read-only check. For a new collection, it checks the validator Docify would install after write approval.

- A confirmed blocking violation disables import for the entire batch. Correct the sources, validate and compare again. The API independently enforces this; the unchecked option cannot bypass a known failure.
- `warn` reports violations without treating them as blocking. `moderate` skips updates to existing documents already invalid under the validator. `off`, no validator and no-write batches are labeled explicitly rather than reported as fully schema-checked.
- Standalone `$jsonSchema` validators are supported. Query/combined validators, insufficient inspection/aggregation permissions, unsupported server capabilities and exceeded resource budgets are reported as **unavailable**, never as a pass. Continuing then requires the separate unchecked-validation acknowledgement; this choice is stored in history.
- The full native schema decides pass/fail. Up to 64 common rule probes provide field explanations, each also evaluated by MongoDB. Some arrays, logical alternatives or uncommon rules can fail the full check without an isolated field explanation. Display values come from the reviewed business document, not raw server errors or unrelated stored values.

The interface shows the first 100 affected documents; **Download destination check** and the full audit include all reported results. Metadata, full destination images and prepared write IDs remain private server-side state, not part of the exported audit.

Before any approved document writes, Docify rechecks the collection identity, validator/settings/collation, preview and relevant data. Schema-checked changed records also re-read their complete prior image and use MongoDB whole-document equality in conditional updates. This broadens conflict detection to preserved fields; it uses MongoDB comparison semantics rather than a byte-level lock or a transaction. Insert IDs checked in preflight are reused in the actual insert. The ten-minute approval period starts when the checks finish.

The schema check alone does not establish unique-index compatibility. V0.6 adds the separate index check described above; write permissions, network reliability and later rule/data changes remain possible failure sources. V0.4 partial/uncertain outcome reporting remains necessary. The compatible legacy flat API path without a comparison remains available; preflight applies to reviewed imports and both workflows in the interface.

Read-only budgets: 100 candidate documents per aggregation command, 14 MiB command/protected-update budget, 64 MiB of full existing update images and a 30-second check budget. Each server operation is bounded. Exceeded budgets produce an explicit unavailable result; use smaller documents/batches or consciously choose unchecked behavior.

## Unique-index checks


Comparison now checks unique values among planned new/changed documents and against existing destination records, including records outside the upload. The review shows the incoming key/source row, index and fields without exporting unrelated destination values or IDs. Known conflicts block the whole batch in the UI and API. The download and full audit retain all results; the screen samples 100 issues. History stores a compact check summary and any explicit unchecked-index choice.

MongoDB performs grouping and destination equality matching. V0.6 supports ascending/descending single or compound unique indexes on identifier-style top-level scalar fields with simple collation, including ordinary sparse membership and missing/null semantics. Updates can retain their own unique values. Existing full unique record-key indexes with custom names are reused. When the required index must be created, the check also inspects unrelated existing record keys and detects conflicting index names before writes.

Partial unique indexes, non-simple collations, dotted index fields, planned arrays/objects, uncommon BSON types, missing permissions and exceeded budgets are explicitly **unavailable**, with reasons. Continuing requires a separate unchecked-index acknowledgment. It cannot bypass conflicts already detected in supported indexes. The schema acknowledgment and index acknowledgment are independent. Values currently held by another record must be released in a separate import, even if that record would release them in this same unordered batch.

Index definitions and native conflict queries are rechecked before index/document writes. Complete update images checked for uniqueness are also re-read and guarded, including when no schema validator exists. Concurrent changes after that recheck can still cause error 11000; MongoDB remains the final authority and existing partial/uncertain reporting still applies. A passing check does not prove write permissions or transaction guarantees.

Application index-check limits: 25,000 planned writes, 32 unique/proposed indexes, 128 total index definitions/1 MiB metadata, 14 MiB commands, 64 MiB full update-image reads and a 30-second budget with bounded operations and no disk spilling. A proposed record-key index may require a full collection scan. These read-only checks require MongoDB 6.0+ and collection/index inspection plus data-read permissions. Comparison creates or modifies no collections, indexes, validators or documents.

See [UPGRADE-v0.6.md](../UPGRADE-v0.6.md) for installation and a duplicate-email acceptance test. Comparison adds `unique_validation`; its full export is `/api/sessions/{session_id}/export/{preview_id}/unique_validation`. Reviewed import accepts `confirm_unchecked_indexes` independently of `confirm_unchecked_validation`. The legacy flat API import without comparison remains compatible and runs neither preflight check.

## Import history and rejection details


History records the attempt time, actual reviewed destination, workflow mode, saved pipeline ID/version when present, preview ID, plan hash, accepted count, reported write counts and outcome. Unapproved requests, invalid/missing previews and comparisons alone do not create an import entry. No existing imports are backfilled.

| Outcome | Meaning |
| --- | --- |
| Running | An approved attempt started; a final result has not been recorded |
| Completed | The importer reported a complete acknowledged result, including a no-write unchanged run |
| Partially completed | Some writes were acknowledged and other known writes failed or conflicted |
| Failed | The attempt failed without an acknowledged successful record result |
| Blocked before writes | A stale/expired review or unavailable pipeline prevented document writes |
| Outcome uncertain | An import-stage exception or acknowledgement failure prevents establishing the complete result |
| Interrupted | A previous server process left an unfinished journal entry; detected when history is next opened |

The journal is started before connecting for an import. If it cannot be started, the request performs no MongoDB document writes. If saving the final journal entry fails after MongoDB returns, the API still returns the acknowledged import report with `history_saved: false` and a warning. Do not mistake a history storage problem for a confirmed database failure. After a restart, an unfinished entry becomes interrupted; compare again to establish the current database state. Run a single server worker using the state directory.

MongoDB error `121` indicates a destination validation rejection. For supported error details, Docify displays the field path, expected rule, received type and a bounded display value from the reviewed input. Nested object and array item paths are supported. Common rules include BSON type, required fields, numeric bounds, string/item length bounds, allowed values and patterns. Raw driver messages, server descriptions/reasons, server-supplied considered values, raw operations and connection settings are not copied into the report. Unsupported or missing details remain explicitly unavailable; Docify does not invent an explanation or change the destination validator.

**Download failed database records** contains every known per-record rejection for that attempt: its key, source location, MongoDB code, interpreted issues and the complete reviewed business document, using Extended JSON for dates. Successful documents are not retained in the journal. Unknown acknowledgements and concurrent conditional-update misses are not assigned guessed per-record outcomes, so the rejection export does not establish all outcomes of an uncertain import. Correct original sources and create a fresh preview/comparison before retrying. The export is a diagnostic JSON envelope, not an automatic replay file.

## Local persistence


Start the server from the same project directory, or set an absolute `DOCIFY_STATE_DIR` in `.env`:

```text
DOCIFY_STATE_DIR=/absolute/path/to/docify-state
```

Defaults are `docify_state/pipelines.sqlite3` for retained pipeline snapshots and `docify_state/history.sqlite3` for import history. Existing `docify_state/pipelines/<id>.json` files remain unchanged legacy backups; SQLite becomes authoritative for each updated pipeline. New database files use owner-only permissions. Older releases cannot read new SQLite pipeline versions. Back up this directory if you need the definitions or reports. Known rejected document values are retained locally for downloads; there is no automatic retention cleanup in this milestone. Stop the server before replacing/restoring the journal. The state directory and `.env` should stay out of Git. Adding an ignore rule does not untrack files already committed.

Pending pipeline-file reviews remain in memory for ten minutes and do not survive restart. Upload sessions and database comparisons remain in memory, expire after one hour/ten minutes respectively, and disappear on restart. History and definitions survive. Import history and pipeline versions are available without a configured MongoDB connection. Run one server per state directory during imports; active-import coordination is local to the process.

## Application API


| Method and path | Purpose |
| --- | --- |
| `GET /api/connection` | Read-only server reachability result, timestamp and sanitized advice |
| `GET /api/sessions/{session_id}/progress` | Process-local comparison/import stage, counts and elapsed seconds |
| `POST /api/design-advice` | Read-only ranking of explicitly supplied layout costs and growth bounds |
| `POST /api/sessions/{session_id}/compare` | Review changes and sampled schema/unique-index reports |
| `GET /api/sessions/{session_id}/previews/{preview_id}/records` | Read-only search, source/error filters and complete-category pages; `download=true` exports all matches |
| `GET /api/pipelines/{id}/versions` | List retained pipeline versions |
| `GET /api/pipelines/{id}/versions/{version}/bundle` | Download a portable configuration |
| `POST /api/pipeline-imports/preview` | Validate/stage a pipeline JSON file for review |
| `POST /api/pipeline-imports/{review_id}/confirm` | Save a new pipeline from reviewed rules |
| `GET /api/pipelines/{id}/versions/{version}/export` | Download the rules used for a version |
| `GET /api/pipelines/{id}/diff?from_version=1&to_version=2` | Compare rules; add `download=true` for the full report |
| `POST /api/pipelines/{id}/versions/{version}/restore` | Restore earlier rules as a new current version |
| `GET /api/sessions/{session_id}/export/{preview_id}/destination_validation` | Complete destination-check report |
| `GET /api/imports?limit=50&offset=0` | Newest-first summary page; limit 1–100; returns total and next offset |
| `GET /api/imports/{run_id}` | Persisted metadata, counts and first 100 known rejection explanations |
| `GET /api/imports/{run_id}/failed` | Complete diagnostic download of known rejected reviewed documents |

Reviewed imports accept `confirm_unchecked_validation: true` only to acknowledge an unavailable check; it cannot override known violations. History entries now retain a compact `destination_validation` summary and `unchecked_validation_confirmed`. Existing history entries need no migration.

Successful import responses include `run_id`, `history_saved`, `failed_total`, and up to 100 failure explanations alongside existing counts. The history/export retain every known rejection even when the response sample is limited.

## Conversion rules and limits


Identifiers and keys retain leading zeros. Keys must be required, non-nullable strings or integers. Matching across datasets is exact and type-aware: `00101` differs from `101`. Unknown values are not silently converted into null tokens. Decimal-to-integer conversions and imprecise numeric conversions are rejected. Ambiguous dates require an explicit `mdy` or `dmy` rule; dates normalize to UTC. Nested object/array schemas and validation are supported in merge assembly. No fuzzy identity resolution, LLM conflict resolution, cross-collection references or chained joins are implemented.

Flat mode retains the first valid document for a differing repeated key; merge mode requires explicit conflict choices. Related rows with conversion errors reject their matching assembled main document, preventing an incomplete relationship snapshot. Full audits retain source lineage, transformation decisions, conflicts and unmatched rows.

This is a local development tool with no accounts. It binds to `127.0.0.1`, checks host headers and blocks cross-origin writes. Do not expose it publicly. Limits: 10 files, 10 MiB/file, 25 MiB/session, 25,000 source records, 500 fields, five concurrent upload sessions, 100 saved pipelines, 100 retained snapshots per pipeline (2 MiB each) and a 64 MiB projected database-read budget per comparison. It is not an end-to-end streaming system or a background-job service.



## Composite identities and measured layouts

Choose multiple **Record identity** fields when one field alone repeats, for example `ticker` and `date`. Validate the mappings, then use **Measure & select fastest** to compare indexed records against grouped arrays using a declared read/update workload or database-import goal. The selector tests approved temporary collections, verifies equivalent facts and applies the lowest measured eligible cost to the preview. Review and compare that representation before approving the actual import. Save the workflow to retain both identity and layout.

Grouped partial uploads preserve earlier records outside the upload. Their logical-record counts differ from storage-document counts. The feature does not migrate an incompatible existing collection. Full measurement scope, growth limits, permissions, stock acceptance checks, pooling and stage timing definitions are in the [V1.12 guide](../UPGRADE-v1.12.md).


## Automatic optimization to import (1.12.2)

Use **Measure & select fastest** with the default automatic grouping search. The optimizer compares storage groupings under the same declared workload, applies its winner and refreshes the preview, schema, counts and destination. An incompatible existing collection is preserved and a compatible optimized collection is chosen automatically. Comparison and destination checks run without another manual selection.

Review the effective destination and logical/storage counts, then click **Approve & import optimized batch**. This click is the final write approval. Failed or blocking checks keep the button disabled, and stale reviews must be refreshed. No document is imported merely by running optimization. A saved optimized pipeline retains the selected grouping and read-workload fields.
