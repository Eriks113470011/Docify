# Docify V1.12 — composite identities and measured application layouts

This release adds measured physical selection to the reviewed application. It does not change frozen model feature code, historical experiments, holdout scores, or the old research planner.

## Upgrade

Keep your existing `.env`, local state directory, models and inputs. Install the updated source and restart your local server:

```bash
source .venv/bin/activate
python3 -m pip install -e .
python3 -m docify.cli serve
```

Refresh the browser; `/api/health` reports `1.12.1`. Existing single-field schemas and saved relationship pipelines remain supported. No existing collection is migrated automatically.

## Patch 1.12.1: repair record identity before measuring

A repeated group label is not a unique logical-record key. A ticker-only preview could previously retain five quotes, reject 501, then measure that reduced set. This patch prevents that path.

**Measure & select fastest** now revisits the original uploaded rows with the reviewed mappings and conversions. For an absent or conflicting single-field key, it checks the grouping fields together with bounded date/identifier candidates. If a consistent combination is found, it rebuilds the preview before timing, shows the old/new identity and recovered counts, and requires the usual destination review and write approval. For the generated stock case, `ticker + date` restores all 506 quotes with zero key rejections. The key selector and saved pipeline use the corrected schema.

The search is evidence based and bounded; uniqueness is not proof of business identity, so review the proposed fields. Docify never adds arbitrary price/value fields or generated row numbers to hide contradictory records. Explicit composite-key conflicts remain unresolved. Conversion failures and exact duplicates retain their own reports. Direct layout measurement refuses a preview with unresolved key conflicts instead of timing only its accepted subset.

If a prior ticker-only batch was already imported, choose a new collection for the corrected identity. The patch preserves existing records and indexes. After updating, restart Docify, refresh the browser, upload/revalidate the sources and rerun measurement; an old report measured on five logical records is not evidence for all 506.

## Importing the five stock files

1. Upload the five CSV files using **Convert records to a shared schema**.
2. Under **Record identity**, select **ticker** and **date**. Review the field mappings and validate. The generated regression fixture contains **506 distinct quotes**; user uploads are not bundled.
3. Choose a database and a new destination collection. In **Automatically select a measured layout**, choose grouping field **ticker** and mutable field **close**.
4. The default goal is **Fastest read/update workload**. Set relative frequencies to your application's expected mix. The starting mix is 20% single-record lookup, 50% complete-group reads, 10% group counts and 20% single-record updates. Insert weight starts at zero. You can instead optimize the **database import stage**.
5. Confirm temporary benchmark writes, then select **Measure & select fastest**. This creates and removes fresh temporary collections in the selected database. It needs collection, index, validation, write and cleanup permissions. It does not reorganize the actual destination.
6. Docify measures indexed records and grouped-record arrays, verifies equivalent logical facts and operations, and applies the lowest median eligible cost to the preview. Review the selected representation, then **Compare with MongoDB** and approve the destination changes and import.
7. Save the validated workflow as a pipeline to retain its composite identity and physical layout. Applying saved rules requires fresh validation/comparison/approval. Remeasure when the workload or expected growth changes.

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
