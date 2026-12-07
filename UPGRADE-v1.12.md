# Docify V1.12 — composite identities and measured application layouts

This release adds measured physical selection to the reviewed application. It does not change frozen model feature code, historical experiments, holdout scores, or the old research planner.

## Upgrade

Keep your existing `.env`, local state directory, models and inputs. Install the updated source and restart your local server:

```bash
source .venv/bin/activate
python3 -m pip install -e .
python3 -m docify.cli serve
```

Refresh the browser; `/api/health` reports `1.12.2`. Existing single-field schemas and saved relationship pipelines remain supported. No existing collection is migrated automatically.

## Patch 1.12.2: apply optimization through the import step

**Measure & select fastest** now completes the preparation workflow automatically:

- The default automatic search compares indexed records and eligible groupings drawn from the immutable identity fields. For stock quotes this includes grouping by ticker and grouping by date. Read/update frequencies and logical group-read predicates stay the same across candidates; changing a storage grouping does not change the questions being timed. The optional read-workload controls describe access patterns, not a manual choice of storage design.
- The fastest eligible measured candidate is applied to the preview and import batch. Logical-record totals, storage-document counts, schema controls, exports and saved rules reflect that choice.
- If the requested collection has unverified or incompatible layout rules, Docify chooses a layout-specific `_optimized_...` collection name automatically. A locally known compatible optimized collection can be reused. The effective destination is displayed in the form, report and final approval. The original collection is unchanged; the destination collection is created only by the approved import.
- Destination comparison, validator checks and uniqueness checks run automatically after optimization. The user reviews the completed result and clicks **Approve & import optimized batch**. That click explicitly approves the shown layout, destination and database changes. Manual non-optimized imports retain their checkboxes. Blocking checks or failed comparisons keep import disabled; optional unavailable checks retain their separate acknowledgement requirements.

Optimization is bounded to up to eight distinct combinations of at most three identity fields, plus indexed records. Limits and candidate exclusions remain visible. Saving an optimized pipeline refreshes its destination review automatically. Changing a destination or invalidating/expiring its review disables the optimized approval until checks are refreshed. Server-side reviewed-import checks are still mandatory for optimized batches; the button is not a bypass.

## Patch 1.12.1: repair record identity before measuring

A repeated group label is not a unique logical-record key. A ticker-only preview could previously retain five quotes, reject 501, then measure that reduced set. This patch prevents that path.

**Measure & select fastest** now revisits the original uploaded rows with the reviewed mappings and conversions. For an absent or conflicting single-field key, it checks the grouping fields together with bounded date/identifier candidates. If a consistent combination is found, it rebuilds the preview before timing, shows the old/new identity and recovered counts, and requires the usual destination review and write approval. For the generated stock case, `ticker + date` restores all 506 quotes with zero key rejections. The key selector and saved pipeline use the corrected schema.

The search is evidence based and bounded; uniqueness is not proof of business identity, so review the proposed fields. Docify never adds arbitrary price/value fields or generated row numbers to hide contradictory records. Explicit composite-key conflicts remain unresolved. Conversion failures and exact duplicates retain their own reports. Direct layout measurement refuses a preview with unresolved key conflicts instead of timing only its accepted subset.

If a prior ticker-only batch was already imported, optimization selects a compatible new collection for the corrected identity. The patch preserves existing records and indexes. After updating, restart Docify, refresh the browser, upload/revalidate the sources and rerun measurement; an old report measured on five logical records is not evidence for all 506.

## Importing the five stock files

1. Upload the five CSV files using **Convert records to a shared schema**, review the mappings and validate. You may explicitly choose ticker + date; Measure can also recover that identity when ticker alone was selected. The generated regression fixture contains 506 distinct quotes; user uploads are not bundled.
2. Keep the default **Automatically compare groupings** search and **Fastest read/update workload** goal, or adjust the access frequencies. The starting mix is 20% lookup, 50% complete logical-group reads, 10% group counts and 20% updates. Insert weight starts at zero; the database-import goal is also available.
3. Confirm temporary benchmark writes and click **Measure & select fastest**. The optimizer measures equivalent logical operations, applies its winner, updates the destination and completes import checks. No existing destination is reorganized by the measurement.
4. Review the selected grouping, effective destination, 506 logical records, storage count and checks. Click **Approve & import optimized batch**. Save the validated workflow if it will be reused; saving refreshes the review automatically.

An indexed-record layout stores 506 physical documents. A ticker-grouped layout stores five physical documents containing the same 506 logical quotes. The UI distinguishes those counts. Grouped imports merge by logical identity and preserve earlier quotes outside a later partial upload; manually configured relationship snapshot arrays keep their existing replacement semantics.

## Identity and write behavior

Composite keys support two to eight required, non-null string, integer or date fields. Docify generates `docify_key` from ordered typed components using SHA-256, avoiding delimiter collisions and preserving string identifiers such as leading-zero codes. Dates use UTC millisecond precision, matching BSON. A new flat composite-key collection receives both a unique derived-key index and a compound unique index on the source identity fields; checks cover existing and incoming conflicts before approval. Changing the composite-key definition changes record identity and requires a compatible pipeline/destination.

Grouped documents use `docify_group_key` and a `docify_records` array. They retain source evidence per logical record. A single changed quote requires one guarded group-document update; unchanged quotes retain their provenance, and an identical replay performs zero document writes. Older records and unrelated destination fields remain intact. A saved local destination-layout catalog lets later batches use the same representation after a restart. Keep that local state or use the saved pipeline when moving installations. Layout settings are stored with a one-way connection identity; connection URIs and credentials are not saved in that catalog.

Every selected layout still passes the application converter, destination schema/uniqueness checks, comparison rechecks and guarded importer. The selection result is not write approval. Existing incompatible collections require a new collection; this release does not migrate them. Imports remain nontransactional across multiple documents. Partial/uncertain outcomes must be checked before another approval.

## What the measurement means

Each eligible candidate uses three trials in alternating order, with two warmups and eight measured repetitions per active operation. Probe records are spread deterministically across the uploaded batch. Operations have equivalent logical results; mutations are restored outside their timers and complete facts are audited afterward. The score is the median trial cost; each workload trial weights operation means using the declared frequencies. Timing variation is shown as the trial minimum–maximum, not a confidence interval.

The database-import goal times fresh collection creation, destination comparison, checks, index setup and acknowledged writes. It excludes earlier upload parsing, matching, human review, independent correctness auditing and cleanup. It is not an end-to-end ingestion throughput claim. Workload measurements are warmed, single-client tests of this batch on this server. They exclude existing destination growth/concurrent traffic and do not establish the fastest possible layout or index strategy. Candidate-specific operation timings, storage/index bytes, input hash, weights, limits and trial costs can be downloaded from **Download timings, operations, and selection evidence**.

A 120-second budget, 64 MiB input/destination-read bounds, 80% of MongoDB's document-size limit and a 10,000-child limit bound this interactive feature. The growth multiplier applies to grouped document sizes and child counts. A failed measurement reports the failure rather than supplying a guessed cost. Cleanup drops only collections created by that measurement with a matching collection UUID; a cleanup problem identifies the affected temporary names.

## Connections and timing visibility

Reachability checks, comparisons, measurements and imports share an application-lifetime PyMongo client and connection pool per URI, closed on shutdown. Automatic driver write retries remain disabled. Pool reuse avoids recreating the client; no speedup percentage is claimed without measurements.

Preview, comparison, import and retained history expose stage timings. Comparison shows pooled connection/ping, record comparison, destination schema validation and uniqueness checks. Imports show rechecks, destination/index setup, write preparation and acknowledged write-command time. Request totals include overhead; do not add nested totals as independent costs or confuse them with full application processing time.

## Acceptance checks

The regression fixture contains five generated stock files (506 fabricated quotes). It mirrors the requested record counts and column shape without bundling uploaded data. Native MongoDB tests cover:

- First import: 506 logical records, in 506 flat or five grouped storage documents.
- Identical replay: zero inserted, modified or attempted document writes.
- One changed quote in a partial upload: exactly one corresponding update; all 506 quotes survive.
- Compound-index conflicts, stale concurrent changes, grouping growth exclusions, mutation restoration, owned temporary cleanup and saved layout compatibility.

```bash
python3 -m pytest -q
DOCIFY_TEST_MONGODB_URI='mongodb://127.0.0.1:27017' \
  python3 -m pytest -q tests/test_measured_layouts.py tests/test_application_integration.py
```

Native tests create unique `docify_test_*` databases and remove only those owned test namespaces. The browser acceptance helper also exercises composite-key selection, measured selection, approved import, zero-write replay and saved-pipeline reuse against a disposable local UI-test database.
