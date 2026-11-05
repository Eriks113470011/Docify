# Docify

**V0.5: check destination schemas before importing, with persistent history and reviewed writes.**

Docify profiles CSV, Excel and JSON sources, suggests schemas and mappings, and lets you review conversions before assembling MongoDB documents. Its merge workflow supports one-to-one objects, one-to-many arrays, exact-key joins, conflict review and lineage. Saved pipelines can be reused on renamed or reordered files. A read-only database comparison shows new, changed and unchanged documents before approved imports.

V0.4 records approved import attempts, including partial and uncertain outcomes, in a local SQLite journal. The history screen works after a restart or after the upload session has been discarded. Known MongoDB rejections include interpreted validation rules when the server supplies supported details, and the rejected reviewed documents can be downloaded for investigation.

## Run locally

Use Python 3.11 or newer. From the project root:

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -e '.[dev]'
python3 -m docify.cli serve
```

Open http://127.0.0.1:8000. The local API reference is at http://127.0.0.1:8000/docs and the machine-readable specification is at `/openapi.json`. On Windows, activate `.venv\Scripts\activate` instead.

Previews and source exports work without MongoDB. To enable comparison/import, put your working URI in a local `.env` alongside `pyproject.toml`:

```text
MONGODB_URI=your-working-connection-uri
DOCIFY_DATABASE=docify_demo
DOCIFY_COLLECTION=students
```

Restart with `python3 -m docify.cli serve --env-file .env`. The explicit file overrides stale exported settings and a missing file is an error. Normal startup automatically reads `.env`, with existing exported environment variables taking priority. Values are loaded without dollar-sign interpolation. Connection credentials remain on the server. Keep your existing working `.env` when upgrading; `.env.example` is only a template. `compose.yaml` provides an optional local MongoDB service for Docker users.

## Destination schema checks in V0.5

Comparison sends complete planned post-images to MongoDB for read-only schema matching. Existing fields preserved by an update, Docify metadata, generated IDs for inserts, relationship replacements and configured unsets are included. Only new/changed documents are checked; unchanged documents receive no writes and are not revalidated.

The check uses MongoDB's own `$jsonSchema` matcher through database-level `$documents` aggregation. It does not create temporary collections, insert test records, modify validators, or use `$out`/`$merge`. It requires a server supporting these operations (MongoDB 6.0+) and permission to inspect collection rules and run the read-only check. For a new collection, it checks the validator Docify would install after write approval.

- A confirmed blocking violation disables import for the entire batch. Correct the sources, validate and compare again. The API independently enforces this; the unchecked option cannot bypass a known failure.
- `warn` reports violations without treating them as blocking. `moderate` skips updates to existing documents already invalid under the validator. `off`, no validator and no-write batches are labeled explicitly rather than reported as fully schema-checked.
- Standalone `$jsonSchema` validators are supported. Query/combined validators, insufficient inspection/aggregation permissions, unsupported server capabilities and exceeded resource budgets are reported as **unavailable**, never as a pass. Continuing then requires the separate unchecked-validation acknowledgement; this choice is stored in history.
- The full native schema decides pass/fail. Up to 64 common rule probes provide field explanations, each also evaluated by MongoDB. Some arrays, logical alternatives or uncommon rules can fail the full check without an isolated field explanation. Display values come from the reviewed business document, not raw server errors or unrelated stored values.

The interface shows the first 100 affected documents; **Download destination check** and the full audit include all reported results. Metadata, full destination images and prepared write IDs remain private server-side state, not part of the exported audit.

Before any approved document writes, Docify rechecks the collection identity, validator/settings/collation, preview and relevant data. Schema-checked changed records also re-read their complete prior image and use MongoDB whole-document equality in conditional updates. This broadens conflict detection to preserved fields; it uses MongoDB comparison semantics rather than a byte-level lock or a transaction. Insert IDs checked in preflight are reused in the actual insert. The ten-minute approval period starts when the checks finish.

A passing schema check does not establish unique-index compatibility, write permissions, network reliability or immunity to later rule/data changes. V0.4 partial/uncertain outcome reporting remains necessary. The compatible legacy flat API path without a comparison remains available; V0.5 preflight applies to reviewed imports and both workflows in the interface.

Read-only budgets: 100 candidate documents per aggregation command, 14 MiB command/protected-update budget, 64 MiB of full existing update images and a 30-second check budget. Each server operation is bounded. Exceeded budgets produce an explicit unavailable result; use smaller documents/batches or consciously choose unchecked behavior.

## Review and import

1. Upload sources or load **Try the student demo** / **Try the merge demo**.
2. Review target schemas, each mapping or explicit skip, and the main dataset/relationships. Confirm the review and validate documents.
3. Resolve or explicitly reject merge conflicts and validate again until no conflicts remain.
4. Choose the database and collection, then **Compare with MongoDB**. This reads accepted incoming keys and relevant fields without creating a collection or index.
5. Review new/changed/unchanged counts, before/after values, relationship removals and the destination schema check. Fix blocking violations; explicitly acknowledge an unavailable check if choosing to continue unchecked. Download the reports if needed.
6. Approve both the database changes and the MongoDB write, then import.
7. Open **Import history** to inspect the outcome, known rejection details and downloads. Compare again before another attempt.

Reviewed imports insert new records, conditionally update changed records and skip unchanged business data, including metadata rewrites. Unrelated database fields are preserved. Missing optional scalar fields are omitted from updates. Merge arrays replace their configured relationship snapshots, including empty arrays; a missing optional related object unsets its configured destination field. Upload complete related-file exports for the main keys in that run. Main documents absent from a batch are never deleted.

Reviews expire after ten minutes. Revalidating or changing the workflow clears the comparison. Before document writes, Docify checks the reviewed preview, saved pipeline version, destination validation policy and relevant destination values again. Unique inserts and expected-value updates guard later races. Batches are not a transaction: some writes can succeed while others fail. Existing collection validators are preserved; approved writes into a new collection install the generated validator and unique record-key index. The account needs the relevant read/write, index and collection permissions.

The interface requires comparison for both workflows. The legacy flat API path without a comparison token retains upsert behavior for compatibility.

## Saved pipelines and the next-batch demo

After validating the merge demo, enter a pipeline name and select **Save validated workflow as new**. A definition stores schemas, mappings, conversion rules, duplicate policies, direct relationships, dataset-role signatures and destination names. Uploaded rows, samples, the MongoDB URI and per-run conflict choices are not saved. **Save new version** replaces the current definition and increments its version; it does not archive older definitions.

For the baseline merge demo, expect **2 accepted main documents, 5 attached related rows and 1 unmatched enrollment**. On an empty collection, comparison shows 2 new records; import inserts 2.

Then load **Load next batch demo**, choose the saved pipeline and **Match uploaded files**. Review the role assignments, select **Check column and type changes**, acknowledge, and **Apply saved workflow**. Review/validate the loaded rules. Expect **3 accepted main documents, 7 attached related rows and 1 unmatched enrollment**. Compare against the baseline: **1 new (Jules), 1 changed (Sam's GPA 3.2 → 3.6), 1 unchanged (Ana)**. Import yields 3 total documents. Comparing again shows 3 unchanged and a repeat import attempts 0 document writes.

Role matching uses headers and observed type names instead of filenames or upload order. Assignments require review. Missing required mapped columns block loading until explicitly replaced. Added columns start skipped; optional missing columns and changed observed types require review. The saved conversion rules still apply. `static/pipeline_demo/students_drift.csv` demonstrates renamed columns, a new Phone column and a nonnumeric GPA. Every unassigned upload must be explicitly ignored.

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

Defaults are `docify_state/pipelines/` for definitions and `docify_state/history.sqlite3` for history. New history database files are created with owner-only permissions. Back up this directory if you need the definitions or reports. Known rejected document values are retained locally for downloads; there is no automatic retention cleanup in this milestone. Stop the server before replacing/restoring the journal. The state directory and `.env` should stay out of Git. Adding an ignore rule does not untrack files already committed.

Upload sessions and database comparisons remain in memory, expire after one hour/ten minutes respectively, and disappear on restart. History and definitions survive. History is available without a configured MongoDB connection.

## API additions

| Method and path | Purpose |
| --- | --- |
| `POST /api/sessions/{session_id}/compare` | Review counts and a sampled `destination_validation` report |
| `GET /api/sessions/{session_id}/export/{preview_id}/destination_validation` | Complete destination-check report |
| `GET /api/imports?limit=50&offset=0` | Newest-first summary page; limit 1–100; returns total and next offset |
| `GET /api/imports/{run_id}` | Persisted metadata, counts and first 100 known rejection explanations |
| `GET /api/imports/{run_id}/failed` | Complete diagnostic download of known rejected reviewed documents |

Reviewed imports accept `confirm_unchecked_validation: true` only to acknowledge an unavailable check; it cannot override known violations. History entries now retain a compact `destination_validation` summary and `unchecked_validation_confirmed`. Existing history entries need no migration.

Successful import responses include `run_id`, `history_saved`, `failed_total`, and up to 100 failure explanations alongside existing counts. The history/export retain every known rejection even when the response sample is limited.

## Conversion rules and limits

Identifiers and keys retain leading zeros. Keys must be required, non-nullable strings or integers. Matching across datasets is exact and type-aware: `00101` differs from `101`. Unknown values are not silently converted into null tokens. Decimal-to-integer conversions and imprecise numeric conversions are rejected. Ambiguous dates require an explicit `mdy` or `dmy` rule; dates normalize to UTC. Nested object/array schemas and validation are supported in merge assembly. No fuzzy identity resolution, LLM conflict resolution, cross-collection references or chained joins are implemented.

The flat student demo expects **5 accepted documents, 5 rejected records and 2 exact duplicates**. Flat mode retains the first valid document for a differing repeated key; merge mode requires explicit conflict choices. Related rows with conversion errors reject their matching assembled main document, preventing an incomplete relationship snapshot. Full audits retain source lineage, transformation decisions, conflicts and unmatched rows.

This is a local development tool with no accounts. It binds to `127.0.0.1`, checks host headers and blocks cross-origin writes. Do not expose it publicly. Limits: 10 files, 10 MiB/file, 25 MiB/session, 25,000 source records, 500 fields, five concurrent upload sessions, 100 saved pipelines and a 64 MiB projected database-read budget per comparison. It is not an end-to-end streaming system or a background-job service.

## Verification and V0.5 walkthrough

See `UPGRADE-v0.5.md` for installation and the block-before-writing/corrected-source walkthrough. `UPGRADE-v0.4.md` describes the earlier partial-failure behavior. See `VERIFICATION.md` for actual test results and limits.

```bash
python3 -m pytest -q
node --check docify/static/app.js
node --check docify/static/merge-ui.js
node --check docify/static/pipeline-ui.js
node --check docify/static/history-ui.js
node --check docify/static/preflight-ui.js
```

With a running local server, `node scripts/check_merge_ui.cjs` checks the real frontend scripts in a minimal DOM-contract harness against local APIs. It saves only synthetic workflow configuration and never imports into MongoDB. It is not a rendered-browser or visual-layout test.

Live integration tests are opt-in, require a separate development URI and create/drop only fresh `docify_test_<random id>` databases:

```bash
DOCIFY_TEST_MONGODB_URI='mongodb://127.0.0.1:27017' python3 -m pytest tests/test_mongo_integration.py tests/test_comparison_integration.py tests/test_history_integration.py tests/test_preflight_integration.py -q
```

The native V0.5 tests require MongoDB 6.0+ and cover the read-only checker, unchanged documents, complete update images, literal values, changed rules and corrected-source imports. The history integration test deliberately uses a combined validator with explicit unchecked acknowledgement to exercise late rejection reporting. Ordinary tests use contract doubles and do not prove Atlas connectivity, permissions or server behavior. The small matching benchmark in `scripts/evaluate.py` is a synthetic regression aid, not a held-out accuracy result or representative throughput benchmark.

The existing CLI analyze/review/preview workflow remains available and does not write to MongoDB. `DEVELOPMENT.md` describes the research evaluation still needed.

## Primary references

- [MongoDB literal-document aggregation](https://www.mongodb.com/docs/manual/reference/operator/aggregation/documents/)
- [MongoDB schema query matching](https://www.mongodb.com/docs/manual/core/schema-validation/use-json-schema-query-conditions/)
- [MongoDB validation levels](https://www.mongodb.com/docs/manual/core/schema-validation/specify-validation-level/)
- [MongoDB validation errors and structured rule details](https://www.mongodb.com/docs/manual/core/schema-validation/handle-invalid-documents/)
- [MongoDB validation changes](https://www.mongodb.com/docs/manual/core/schema-validation/update-schema-validation/)
- [PyMongo bulk writes](https://www.mongodb.com/docs/languages/python/pymongo-driver/current/crud/bulk-write/)
