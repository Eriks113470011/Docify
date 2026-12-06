# Docify

**V1.10: add four Valentine-inspired matching scenarios, nested JSON import checks, and a controlled comparison of batched MongoDB uniqueness checks.**

Docify profiles CSV, Excel and JSON sources, suggests schemas and mappings, and lets you review conversions before assembling MongoDB documents. Its merge workflow supports one-to-one objects, one-to-many arrays, exact-key joins, conflict review and lineage. Saved pipelines can be reused on renamed or reordered files. A read-only database comparison shows new, changed and unchanged documents before approved imports.

V0.4 records approved import attempts, including partial and uncertain outcomes, in a local SQLite journal. The history screen works after a restart or after the upload session has been discarded. Known MongoDB rejections include interpreted validation rules when the server supplies supported details, and the rejected reviewed documents can be downloaded for investigation.

## Final benchmark extension (V1.10)

[UPGRADE-v1.10.md](UPGRADE-v1.10.md) contains complete Mac commands and interpretation limits. `prepare-final-benchmark` creates new flat/nested matching fixtures for unionable, view-unionable, joinable and semantically-joinable relationships, plus separate nested JSON import tasks. `benchmark-relatedness` reports matching quality, ranking, time and worker memory by scenario. `benchmark-imports --unique-check-mode batched` profiles and groups equivalent MongoDB conflict checks; `compare-import-runs` rejects changed inputs, code, predictions or correctness in the before/after comparison. Both experiment paths support a frozen one-use source-family holdout.

The extension uses the same frozen Docify models and COMA-with-values baseline. The four scenarios describe dataset relationships, not four extra model configurations. Semantic column correspondences do not establish semantic row identity or authorize MongoDB merges; the nested workflow uses supplied schemas and simulated review. The batching optimization remains opt-in for benchmarks, with the existing browser default preserved.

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

## Shared import comparison in V1.9

`prepare-import-comparison` creates completely labeled synthetic application tasks at 100, 1,000 and optional 10,000 source rows. `benchmark-imports` compares the existing hybrid, a new bounded column-format/conversion refinement, COMA with values, and the **same refinement applied to COMA**. Optional frozen classical/text/measurement model files are accepted as additional configurations. All use the same source/reference sample window, target schema, one-to-one import resolver, preview engine and, with `--backend mongodb`, the actual application comparison, destination validation, unique checks, guarded writes and isolated import journal. Reports separate unassisted results from oracle-reviewed corrections; final business facts and no-write replay are checked for both systems. Generated evaluation families remain separate until a one-use frozen protocol is released.

`propose-import` exposes the new reference-aware matcher as an opt-in application CLI that creates an **unapproved** review plan compatible with the existing `preview` command. It never imports data, confirms mappings or changes the web application's default suggestions. Formatting resemblance does not establish semantic equivalence. See [UPGRADE-v1.9.md](UPGRADE-v1.9.md) for Mac setup, pilot, scaling, real-corpus format and final-evaluation instructions. Existing WDC matching and physical database-design benchmarks keep their existing protocols.

## Measurement-feature experiments in V1.8

`train-measurements-wdc` fits four declared lexical/control, unit, quantity and combined configurations using training labels only and the existing TF–IDF vocabulary. It freezes its design before parsing labels and uses development data for a fixed threshold-selection policy. Existing models are unchanged. New models work with `benchmark-external` on the same shared row window, and `analyze-external` compares their known errors and unresolved proposals without rescoring. See [UPGRADE-v1.8.md](UPGRADE-v1.8.md) for complete Mac training, comparison and analysis commands.

These are experimental learned header cues, not unit conversion, hard rejection rules, production suggestions or a new MongoDB layout planner. The development set informed their design, and no independent evaluation or superiority claim is made.

## External matching comparisons in V1.7

`prepare-external` explicitly downloads and verifies the NLTK resources used by Valentine 1.0.0. `benchmark-external` compares COMA schema-only, COMA with values, Cupid and DistributionBased with existing frozen Docify models. All methods receive the same capped table rows and retain their native normalization and decision policies. Missing external proposals retain null scores, and unlisted labels remain unknown.

Reports include precision, recall, F1, scoring time, whole-worker memory, F1 point differences and time reductions versus a declared baseline. Cold-process and warm-session modes retain repeated prediction checks, frozen input identities, logs and candidate evidence. See [UPGRADE-v1.7.md](UPGRADE-v1.7.md) for complete setup and run commands.

DistributionBased now checks its CBC optimizer before any matching worker starts. If the bundled binary cannot run on Apple Silicon, install native CBC with `brew install cbc` and use `--cbc /opt/homebrew/bin/cbc` (or the binary under `brew --prefix cbc`). The selected executable is tested, fingerprinted and passed to Valentine's existing optimization through PuLP; scoring rules are unchanged. The upgrade guide includes a solver-only development pilot and retry instructions.

`analyze-external` audits a completed development run and compares two frozen methods without scoring again. It exports missed matches, extra false positives, errors shared by both methods, unresolved disagreements and an exploratory paired table-pair bootstrap interval. It verifies stored policies, full candidate coverage, metric counts and run checksums, preserves missing native scores as null, and keeps the regression split out of this model-development workflow. No raw datasets, encoder or optional matching dependencies are needed to inspect the saved evidence. See the upgrade guide for the command using `wdc-v17-development-002`.

This adds research CLI comparisons; the application suggestion workflow and database planner keep their existing behavior. Development and explicitly declared WDC regression runs do not establish independent holdout superiority or a comparison with an external database designer. The shared row window differs from historical full-table runs: rerun all compared methods together.

## Practical database benchmarks in V1.6.1

`database-suite` generates pinned student/course/enrollment data, evaluates the five selected frozen matchers, applies one explicit shared layout/index policy, loads isolated local MongoDB namespaces, and measures equivalent queries and updates after full data/result correctness checks. It compares a typed CSV import with generated ObjectIds and original headers, a business-ID minimal-index baseline, three layout controls and model pipelines across configurable sizes and access patterns. Reports separate model preparation, loading, query latency, storage and resources, and group models that produce identical physical designs.

This is an experimental synthetic CLI benchmark with a shared rule planner, not five trained database designers or production UI model integration. Incorrect automatic mappings are blocked; optional oracle-assisted corrections are labeled. Start with the dedicated server in `compose.benchmark.yaml` and the complete smoke/pilot/scaling commands in [UPGRADE-v1.6.1.md](UPGRADE-v1.6.1.md). The new CSV arm streams source files without custom indexes or validators; its query adapters use business fields. `prepare-compass-import`, `check-compass-import` and `cleanup-compass-import` support an optional manual stored-data parity check. Automated load times are Python importer timings, not Compass GUI timings. Prepare new plans after upgrading; previous reports remain readable. The benchmark uses its own loopback URI and generated owned namespaces; existing model files need no retraining.

## Repeatable benchmark experiments in V1.5

`benchmark-suite` compares frozen models in isolated fresh-process and warm-session workers with repeated scoring, native-inclusive RSS samples, prediction parity checks, explicit label/proposal counts and JSON/CSV/static HTML reports. `analyze-benchmark` audits saved errors and baseline disagreements without rerunning models. `reserve-benchmark` and `freeze-benchmark` prepare a procedural single-release holdout workflow for a future independently sourced, reviewed CSV-pair corpus. No new real corpus or labels are bundled; existing WDC test results remain regression evidence.

Install `.[benchmarks]` in addition to the dependencies needed for your models. No model retraining is needed. See [UPGRADE-v1.5.md](UPGRADE-v1.5.md) for commands using your existing model files, report definitions, measurement limits and the second-corpus format. These measurements evaluate column matching, not MongoDB throughput or complete row conversion.

## Semantic matching in V1.4

V1.4 adds a pinned local MiniLM CPU encoder, a semantic logistic head and a semantic-plus-rules head. Only the heads train on explicit WDC train labels; development selects thresholds. Compare all seven learned models and four rule controls without changing the production review/import workflow. Encoder downloads are explicit and verified; later inference stays local with runtime telemetry disabled before import.

See [UPGRADE-v1.4.md](UPGRADE-v1.4.md) for installation, the one-time encoder download, training/comparison commands, memory measurement scopes and test instructions. These are column-matching experiments, not database performance measurements.

## Lexical NLP and combined matching in V1.3

`train-text-wdc` fits a train-only TF-IDF vocabulary/IDF and supervised pair classifier. Choose `tfidf` for headers plus sampled values, `tfidf-rules` to combine six text similarities with the four original rule features, or `tfidf-headers` for a header-only input ablation. These CPU-friendly classical NLP models need the existing optional `models` dependency; inference runs from validated JSON without scikit-learn. Vocabulary selection uses explicit frequency/lexicographic ties and reports selected-term hashes for reproducibility. Vocabulary may retain sensitive source tokens and stays local.

The existing `evaluate-wdc` command now accepts up to five frozen models alongside four rule controls. It preserves V1.2 artifacts and pair predictions, reports review proposal counts and artifact sizes, and optionally measures Python scoring allocations separately from untraced timing with `--measure-memory`. This allocation measurement excludes loaded model state/native memory and is not full per-model resident RAM.

On the same 87-pair WDC subset, full TF-IDF with deterministic vocabulary selection reached F1 0.715 and combined text/rules 0.712 versus the frozen boosted-tree baseline's 0.665. Combined achieved higher recall with more false positives. These preliminary partial-label results do not establish significance, synonym understanding, database throughput or production readiness. The production matcher and approvals retain their behavior.

See [UPGRADE-v1.3.md](UPGRADE-v1.3.md) for the lexical baseline's input/feature definitions, limits and reproducible comparison.

## Real column-pair benchmark introduced in V1.2

Use your downloaded T2D-SM-WH ZIP with `prepare-wdc`, `train-wdc` and `evaluate-wdc`. The adapter preserves official splits, positional column identity and supplied positive/negative labels. Unlisted pairs remain unknown. It compares all four rule controls and both learned models with pair precision/recall/F1, ranking recall, review proposal counts and timing. It does not invent expected MongoDB documents or row-conversion truth.

The uploaded benchmark has 71 train, 18 development and 89 test table pairs. Two test source tables exactly duplicate training tables; evaluation blocks by default and requires explicit, reported exclusions. The initial 87-pair subset yields labeled-pair F1 0.659 for logistic regression and 0.665 for boosted trees, versus 0.616 for the best rule controls. This preliminary adapted-protocol result is not a complete official-benchmark reproduction or proof of statistical significance.

See [UPGRADE-v1.2.md](UPGRADE-v1.2.md) for setup, exact commands, archive audit, expected results and interpretation. Input data, trained weights and run outputs stay local. Existing ingestion and V1.1 evaluation remain available.

## Offline models introduced in V1.1

Install the optional training dependencies and fit the bundled synthetic engineering demo:

```bash
python3 -m pip install -e '.[dev,models]'
python3 -m docify.cli train --manifest evaluation/training-demo.json --model logistic --output model-runs/logistic-001
python3 -m docify.cli train --manifest evaluation/training-demo.json --model gradient-boosting --output model-runs/boosted-001
python3 -m docify.cli evaluate-model --manifest evaluation/training-demo.json --model model-runs/boosted-001/model.json --split test --output model-runs/boosted-test-001
```

Open the evaluation's `report.md` and `summary.json`. Weights use train labels; the recommendation threshold uses development labels; frozen test evaluation rejects training/selection source overlap. JSON models generate unconfirmed offline suggestions. Reports compare four rule controls, mapping/review metrics, oracle conversion and conversion using each method's actual predictions, with explicit coverage for blocked mappings. Model quality is experimental; this tiny synthetic corpus is not a research benchmark. The interface and MongoDB review/write gates retain the existing rule matcher.

See [UPGRADE-v1.1.md](UPGRADE-v1.1.md) for both learners, expected demo results, safe JSON artifacts, the NASDAQ development baseline, research split preparation and timing limits. No real pilot data or model weights are published with this update.

## Rule evaluation introduced in V1.0

Run a pinned, labeled corpus through the actual parsers, field matchers and conversion engine without connecting to MongoDB:

```bash
python3 -m docify.cli evaluate --manifest evaluation/smoke/manifest.json --split smoke --output evaluation-runs/smoke-001
```

Open the new run's `report.md`. The runner compares exact names, fuzzy names, aliases and the current hybrid; reports mapping/type accuracy with numerators and denominators; checks complete expected document types/values, safe rejections and duplicates; and exports labeled candidate features for later model work. Conversion uses independently labeled oracle mappings, so its score is separate from mapping quality. Input/code hashes, dependency versions, stage timing and fresh-worker process peak RSS make runs traceable. Prior output directories are never overwritten.

The bundled three-domain smoke corpus has 18 fields and 16 rows and is entirely synthetic. Use it to check the evaluator. Real-data accuracy, representative performance and live MongoDB behavior require separate evidence. Source-family groups and identical source bytes cannot cross `smoke`, `train`, `development` and `test` splits. Candidate exports omit raw values but retain potentially sensitive field names/labels; keep real corpora/reports local. The existing interface, review gates, database adapters and persistence formats are preserved.

See [UPGRADE-v1.0.md](UPGRADE-v1.0.md) for installation, labels, metrics, limits and dataset preparation, and [RESEARCH.md](RESEARCH.md) for real-data/database testing and the subsequent model sequence. The earlier `scripts/evaluate.py` remains a tiny legacy regression aid.

## Searchable record previews in V0.9

Accepted, Rejected, Exact duplicates and Unmatched tabs now browse the complete stored category with 25/50/100-item pages, literal text search and primary-source filters. Rejected entries add field/code diagnostics, with both filters matching the same issue. Facet counts describe the whole category and count entries once per field/code. Download every matching entry, including original values/provenance, independently of the visible page.

**These are view filters. Comparison and import still use the entire validated accepted batch.** The browser and write acknowledgment explicitly display that full count. Browsing neither changes documents nor consumes approvals, and hiding a blocking record does not bypass destination checks. Source filtering uses the entry's primary source; text search also covers its nested original values and issue text.

Try **the large preview demo**: two synthetic CSV files yield 150 accepted documents, four rejected entries and one exact duplicate after the preset schema/mappings are reviewed. Search for `00135` to find an entry beyond the initial 100-record API sample. The existing preview POST shape remains compatible; the new read-only record endpoint supplies full-category pages and filtered downloads.

Filters operate on in-memory stored previews; this is not streaming ingestion or a higher batch/record limit. Conflict resolution and database/history report sampling remain unchanged. See [UPGRADE-v0.9.md](UPGRADE-v0.9.md) for the demo, import-scope check, exact search semantics and API parameters.

## Portable pipeline files in V0.8

Open a retained version in **Pipeline versions** and choose **Download portable pipeline**. In the receiving installation, use **Transfer pipelines** to preview the JSON, inspect its rules and source-role signatures, enter a local name/database/collection, acknowledge the review, and save a separate pipeline at v1. The source pipeline and its history are preserved. Existing V0.7 rule snapshots are accepted too, with an explicit no-transfer-checksum label.

Portable bundles contain configuration rather than source records, runtime MongoDB credentials or local identity/history. They use a versioned format and SHA-256 accidental-change check; the checksum does not authenticate the author. Strict JSON/model and header/relationship checks run with zero source rows. File hints never open paths or URLs. Past approvals, ignored-upload references and record-specific conflict decisions are reset.

File review and configuration copying require neither upload sessions nor MongoDB. After saving, match source files to the new pipeline, review/validate and compare before approved document writes. A transfer does not grant MongoDB write approval or automatically apply a workflow. The receiving environment supplies its own connection settings.

Files and normalized definitions are limited to 2 MiB. Five pending reviews are kept in memory for ten minutes each; the oldest is evicted when another is added. Successful confirmation consumes the review so replay cannot create extra copies. Failed storage transactions leave no partial copy and can be retried. See [UPGRADE-v0.8.md](UPGRADE-v0.8.md) for transfer/copy/reuse acceptance steps and API contracts.

## Pipeline version history in V0.7

**Save new version** now retains the prior configuration instead of overwriting it. Open **Pipeline versions** to inspect schemas, mappings, conversion rules, relationships, source-role signatures and destinations. Compare any retained version with the current one, download the selected rules or full comparison, and restore an earlier configuration as a new version. Restoring v1 after v2 creates v3 and keeps both earlier snapshots.

Restoration changes saved rules and destination names; it does not write or undo MongoDB documents. Affected database reviews/exports are invalidated, and the restored current workflow must be matched to files, applied, reviewed, validated and compared before importing. Import-history details link to the retained pipeline rules used for that attempt. Viewing/restoring versions works without an upload session or MongoDB connection.

New snapshots live in local SQLite, with atomic version increments, expected-version checks and checksums for accidental snapshot corruption. The application appends versions and never rewrites prior snapshot rows. Existing JSON pipelines are read without rewriting their files; their current definition is retained on the first subsequent save/restore. Versions overwritten before V0.7 cannot be recovered. Checksums are not an externally signed/tamper-proof audit mechanism.

Limits: 100 pipelines, 100 retained snapshots per pipeline, 2 MiB per snapshot and 100 displayed diff paths. Full downloads retain every reported change. Stable role/field lists have individual changes when their identifiers and order match; reordered/resized lists are shown as whole changed values. New saves fail at the limit without pruning history. See [UPGRADE-v0.7.md](UPGRADE-v0.7.md) for the v1 → v2 → v3 restoration walkthrough and API routes.

## Unique-index checks in V0.6

Comparison now checks unique values among planned new/changed documents and against existing destination records, including records outside the upload. The review shows the incoming key/source row, index and fields without exporting unrelated destination values or IDs. Known conflicts block the whole batch in the UI and API. The download and full audit retain all results; the screen samples 100 issues. History stores a compact check summary and any explicit unchecked-index choice.

MongoDB performs grouping and destination equality matching. V0.6 supports ascending/descending single or compound unique indexes on identifier-style top-level scalar fields with simple collation, including ordinary sparse membership and missing/null semantics. Updates can retain their own unique values. Existing full unique record-key indexes with custom names are reused. When the required index must be created, the check also inspects unrelated existing record keys and detects conflicting index names before writes.

Partial unique indexes, non-simple collations, dotted index fields, planned arrays/objects, uncommon BSON types, missing permissions and exceeded budgets are explicitly **unavailable**, with reasons. Continuing requires a separate unchecked-index acknowledgment. It cannot bypass conflicts already detected in supported indexes. The schema acknowledgment and index acknowledgment are independent. Values currently held by another record must be released in a separate import, even if that record would release them in this same unordered batch.

Index definitions and native conflict queries are rechecked before index/document writes. Complete update images checked for uniqueness are also re-read and guarded, including when no schema validator exists. Concurrent changes after that recheck can still cause error 11000; MongoDB remains the final authority and existing partial/uncertain reporting still applies. A passing check does not prove write permissions or transaction guarantees.

Index-check limits: 1,000 planned writes, 32 unique/proposed indexes, 128 total index definitions/1 MiB metadata, 14 MiB commands, 64 MiB full update-image reads and a 30-second budget with bounded operations and no disk spilling. A proposed record-key index may require a full collection scan. These read-only checks require MongoDB 6.0+ and collection/index inspection plus data-read permissions. Comparison creates or modifies no collections, indexes, validators or documents.

See [UPGRADE-v0.6.md](UPGRADE-v0.6.md) for installation and a duplicate-email acceptance test. Comparison adds `unique_validation`; its full export is `/api/sessions/{session_id}/export/{preview_id}/unique_validation`. Reviewed import accepts `confirm_unchecked_indexes` independently of `confirm_unchecked_validation`. The legacy flat API import without comparison remains compatible and runs neither preflight check.

## Destination schema checks in V0.5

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

## Review and import

1. Upload sources or load **Try the student demo** / **Try the merge demo**.
2. Review target schemas, each mapping or explicit skip, and the main dataset/relationships. Confirm the review and validate documents.
3. Resolve or explicitly reject merge conflicts and validate again until no conflicts remain.
4. Choose the database and collection, then **Compare with MongoDB**. This reads relevant fields and destination constraints without creating a collection or index; a proposed record-key index can require checking the full collection.
5. Review new/changed/unchanged counts, before/after values, relationship removals and both destination checks. Fix blocking violations/conflicts; explicitly acknowledge each unavailable check if choosing to continue unchecked. Download the reports if needed.
6. Approve both the database changes and the MongoDB write, then import.
7. Open **Import history** to inspect the outcome, known rejection details and downloads. Compare again before another attempt.

Reviewed imports insert new records, conditionally update changed records and skip unchanged business data, including metadata rewrites. Unrelated database fields are preserved. Missing optional scalar fields are omitted from updates. Merge arrays replace their configured relationship snapshots, including empty arrays; a missing optional related object unsets its configured destination field. Upload complete related-file exports for the main keys in that run. Main documents absent from a batch are never deleted.

Reviews expire after ten minutes. Revalidating or changing the workflow clears the comparison. Before document writes, Docify checks the reviewed preview, saved pipeline version, destination validation policy and relevant destination values again. Unique inserts and expected-value updates guard later races. Batches are not a transaction: some writes can succeed while others fail. Existing collection validators are preserved; approved writes into a new collection install the generated validator and unique record-key index. The account needs the relevant read/write, index and collection permissions.

The interface requires comparison for both workflows. The legacy flat API path without a comparison token retains upsert behavior for compatibility.

## Saved pipelines and the next-batch demo

After validating the merge demo, enter a pipeline name and select **Save validated workflow as new**. A definition stores schemas, mappings, conversion rules, duplicate policies, direct relationships, dataset-role signatures and destination names. Uploaded rows, samples, the MongoDB URI and per-run conflict choices are not saved. **Save new version** increments the current version and retains the previous definition. Open **Pipeline versions** to compare or restore retained rules.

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

Defaults are `docify_state/pipelines.sqlite3` for retained pipeline snapshots and `docify_state/history.sqlite3` for import history. Existing `docify_state/pipelines/<id>.json` files remain unchanged legacy backups; SQLite becomes authoritative for each updated pipeline. New database files use owner-only permissions. Older releases cannot read new SQLite pipeline versions. Back up this directory if you need the definitions or reports. Known rejected document values are retained locally for downloads; there is no automatic retention cleanup in this milestone. Stop the server before replacing/restoring the journal. The state directory and `.env` should stay out of Git. Adding an ignore rule does not untrack files already committed.

Pending pipeline-file reviews remain in memory for ten minutes and do not survive restart. Upload sessions and database comparisons remain in memory, expire after one hour/ten minutes respectively, and disappear on restart. History and definitions survive. Import history and pipeline versions are available without a configured MongoDB connection. Run one server per state directory during imports; active-import coordination is local to the process.

## API additions

| Method and path | Purpose |
| --- | --- |
| `POST /api/sessions/{session_id}/compare` | Review changes and sampled schema/unique-index reports |
| `GET /api/sessions/{session_id}/previews/{preview_id}/records` | Read-only search, source/error filters and complete-category pages; `download=true` exports all matches |
| `POST /api/preview-browser-demo` | Analyze the bundled synthetic large preview demo |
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

The flat student demo expects **5 accepted documents, 5 rejected records and 2 exact duplicates**. Flat mode retains the first valid document for a differing repeated key; merge mode requires explicit conflict choices. Related rows with conversion errors reject their matching assembled main document, preventing an incomplete relationship snapshot. Full audits retain source lineage, transformation decisions, conflicts and unmatched rows.

This is a local development tool with no accounts. It binds to `127.0.0.1`, checks host headers and blocks cross-origin writes. Do not expose it publicly. Limits: 10 files, 10 MiB/file, 25 MiB/session, 25,000 source records, 500 fields, five concurrent upload sessions, 100 saved pipelines, 100 retained snapshots per pipeline (2 MiB each) and a 64 MiB projected database-read budget per comparison. It is not an end-to-end streaming system or a background-job service.

## Verification and upgrade walkthroughs

See `UPGRADE-v1.4.md` for semantic experiments, `UPGRADE-v1.3.md` for lexical/combined experiments and `UPGRADE-v1.2.md` for the WDC baseline, `UPGRADE-v1.1.md` for complete-mapping training/comparison, and `UPGRADE-v1.0.md` for the original rule evaluation walkthrough. `UPGRADE-v0.9.md` covers searchable previews. `UPGRADE-v0.8.md` covers portable pipelines. `UPGRADE-v0.7.md` covers version restoration. `UPGRADE-v0.6.md` covers duplicate-email checks. `UPGRADE-v0.5.md` covers schema checks. `UPGRADE-v0.4.md` describes the earlier partial-failure behavior. See `VERIFICATION.md` for actual test results and limits.

```bash
python3 -m pytest -q
node --check docify/static/app.js
node --check docify/static/merge-ui.js
node --check docify/static/pipeline-ui.js
node --check docify/static/history-ui.js
node --check docify/static/preflight-ui.js
node --check docify/static/unique-ui.js
node --check docify/static/pipeline-history-ui.js
node --check docify/static/pipeline-transfer-ui.js
node --check docify/static/preview-browser-ui.js
```

V0.7 storage tests use real local SQLite for snapshot retention, rollback, concurrent connections and fresh-process persistence.

With a running local server, `node scripts/check_merge_ui.cjs` checks the real frontend scripts in a minimal DOM-contract harness against local APIs. It saves only synthetic workflow configuration and never imports into MongoDB. It is not a rendered-browser or visual-layout test.

Live integration tests are opt-in, require a separate development URI and create/drop only fresh `docify_test_<random id>` databases:

```bash
DOCIFY_TEST_MONGODB_URI='mongodb://127.0.0.1:27017' python3 -m pytest tests/test_mongo_integration.py tests/test_comparison_integration.py tests/test_history_integration.py tests/test_preflight_integration.py tests/test_unique_integration.py -q
```

The native V0.5/V0.6 tests require MongoDB 6.0+ and cover scalar unique-index conflicts, compound sparse/null keys, proposed-index builds, competing writers, the read-only schema checker, unchanged documents, complete update images, literal values, changed rules and corrected-source imports. The history integration test deliberately uses a combined validator with explicit unchecked acknowledgement to exercise late rejection reporting. Ordinary tests use contract doubles and do not prove Atlas connectivity, permissions or server behavior. The small matching benchmark in `scripts/evaluate.py` is a synthetic regression aid, not a held-out accuracy result or representative throughput benchmark.

The existing CLI analyze/review/preview workflow remains available and does not write to MongoDB. `DEVELOPMENT.md` and `RESEARCH.md` describe the real-data evidence and model work still needed.

## Primary references

- [SQLite transaction isolation](https://www.sqlite.org/isolation.html)
- [SQLite atomic commits](https://www.sqlite.org/atomiccommit.html)
- [MongoDB unique-index semantics](https://www.mongodb.com/docs/manual/core/index-unique/)
- [MongoDB sparse-index membership](https://www.mongodb.com/docs/manual/core/index-sparse/)
- [PyMongo collection API](https://pymongo.readthedocs.io/en/stable/api/pymongo/collection.html)
- [MongoDB literal-document aggregation](https://www.mongodb.com/docs/manual/reference/operator/aggregation/documents/)
- [MongoDB schema query matching](https://www.mongodb.com/docs/manual/core/schema-validation/use-json-schema-query-conditions/)
- [MongoDB validation levels](https://www.mongodb.com/docs/manual/core/schema-validation/specify-validation-level/)
- [MongoDB validation errors and structured rule details](https://www.mongodb.com/docs/manual/core/schema-validation/handle-invalid-documents/)
- [MongoDB validation changes](https://www.mongodb.com/docs/manual/core/schema-validation/update-schema-validation/)
- [PyMongo bulk writes](https://www.mongodb.com/docs/languages/python/pymongo-driver/current/crud/bulk-write/)
