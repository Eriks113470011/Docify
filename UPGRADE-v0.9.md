# Docify V0.9: search and page through record previews

V0.8 is merged into `main` at `0c6b791f4b14143a43b1ef6b51405f2d9900c78a`. V0.9 adds read-only search, primary-source filters, rejection diagnostics, pagination and matching-record downloads for accepted, rejected, duplicate and unmatched preview entries.

**View filters do not select document writes.** Database comparison and import still use the entire validated accepted batch. The interface displays its full accepted-document count alongside the browser and in the write acknowledgment.

## Install

Stop the current server. From your project directory:

```bash
git fetch origin
git switch --track origin/codex/v0.9-preview-browser
source .venv/bin/activate
python3 -m pip install -e '.[dev]'
python3 -m docify.cli serve --env-file .env
```

If the local branch already exists, use `git switch codex/v0.9-preview-browser`. Keep your working `.env` and entire `docify_state/` directory. Refresh with Command+Shift+R; the header should show **0.9**. There is no persisted-state migration in this update.

## Main test: inspect a batch larger than 100 records

### 1. Load and validate the bundled large preview demo

1. Choose **Try the large preview demo** in Add sources. It selects flat conversion mode and loads two synthetic CSV files with a preset target schema.
2. Review all six mappings: `student_id`, `name` and `score` from each source. Student IDs are required, non-nullable strings; score is a required, non-nullable integer with minimum 0.
3. Approve the review and validate.

Expect:

| Category | Count |
| --- | --- |
| Source records | 155 |
| Accepted documents | 150 |
| Rejected entries | 4 |
| Exact duplicates | 1 |
| Accepted from students.csv | 145 |
| Accepted from other.csv | 5 |

The four rejections represent a non-integer score, a missing score, a below-minimum score and a conflicting repeated student ID. One identical repeated student record is an exact duplicate.

### 2. Browse past the initial API sample

The Accepted tab initially shows 25 items. Use **Next page** and **Previous page**, or choose 50/100 items per page. Continue beyond the first 100 records. Order remains the validated preview's original order.

Search for `00135`, then choose **Apply filters**. Expect one matching item, Student 135. This item is beyond the initial 100-entry preview response and is fetched from the full stored preview. The import-scope label and write acknowledgment must still state **all 150 accepted documents**.

Choose **Download matching records**. Expect one full accepted entry inside a JSON envelope with the applied filters, matching/category counts and import-scope information. Full preview exports still contain all 150 accepted documents. Filtered downloads include every match rather than only the visible page.

### 3. Filter by primary source

Clear the search. Select **other.csv [source_2] (5)** and apply. Expect five accepted items. Facet counts describe the whole selected category, so both files' original category counts remain available while a filter is active.

Primary source means the entry's own source. In merged previews, an accepted assembled document normally belongs to its main source, even when its original-value/provenance sections contain related rows from other files. Search can still find those nested original values.

### 4. Diagnose rejected entries

Switch to **Rejected**. Category changes reset the view filters and page position. Expect four rejected entries.

Select error field `score` and error code `required`, then apply. Expect the entry with original student ID `00992`. Field and code must belong to the same error on an entry. A record with a score conversion error and an unrelated required-field error would not match this pair.

Counts beside error fields/codes count each rejected entry once per field/code. They describe the whole rejected category, not only the current filtered subset. Error messages and original values remain available. Rejected assembled merge documents also expose their partial document in a details panel.

Switch to **Exact duplicates** to inspect the duplicate entry. For **Unmatched**, use the merge demo or next-batch demo; the flat large preview has no unmatched relationships. **MongoDB validator** continues to show the validator as static JSON.

## Confirm the import scope

Use a fresh destination such as `docify_demo.students_v09`. With only Student 135 visible, compare with MongoDB. On an empty collection the comparison should still report **150 new documents**.

Review the destination schema/unique-index checks and the full-batch write count. If you approve/import this synthetic test batch, expect **150 inserted**, including the accepted records hidden by the view filter. Rejected and duplicate entries are excluded by the validated preview as before. Import history retains the full attempt counts.

If a supported destination rule blocks a record, hiding that record with a view filter does not bypass the block. Correct the source/rules and validate/compare again using the normal workflow.

## Search and browser behavior

- Search is a case-insensitive literal substring, with whitespace around the query trimmed. It covers business document values, original values, source labels/locations, record keys, error details, unmatched reasons/targets and previous-source values for duplicates. JSON dictionary property names and transformation/lineage-only metadata are not searched as separate fields.
- Regular expressions, fuzzy matching and query operators are not used. For example, `^Student` searches for a literal caret rather than matching every name beginning with Student.
- Primary-source filters use exact dataset IDs; error filters use exact fields/codes. The search phrase and selected filters are combined.
- Editing a filter hides the matching-record download and disables page navigation until the filters are applied. Changing the category clears its filters; changing page size restarts from the first matching page.
- A new validation resets browser state. Late replies from an older category/preview/session are ignored. Empty results show a clear message; expired sessions/previews require validation or reupload using the existing lifecycle.
- Matching-record downloads are diagnostic envelopes containing full matching entries and category/filter metadata. They are not automatic MongoDB import/replay plans.

The browser covers Accepted, Rejected, Exact duplicates and Unmatched tabs. Conflict resolution, database change/schema/index reports and import-history detail sampling retain their existing review/download behavior.

## API

`GET /api/sessions/{session_id}/previews/{preview_id}/records`

| Parameter | Meaning |
| --- | --- |
| `kind` | accepted (default), rejected, duplicates or unmatched |
| `q` | Literal text search, up to 100 characters |
| `source_id` | Exact primary dataset ID, up to 64 characters |
| `error_field` | Exact error field, rejected only; up to 256 characters |
| `error_code` | Exact error code, rejected only; up to 64 characters |
| `offset` | Requested start, 0–100000; excessive offsets clamp to the last matching page |
| `limit` | 1–100 items, default 25 |
| `download` | true returns all matching entries as an attachment |

Responses include `records`, `category_total`, `matched_count`, `offset`, `requested_offset`, `limit`, `previous_offset`, `next_offset`, `facets`, applied `filters`, `preview_id`, `import_accepted_count` and a scope note. Downloads use offset 0, no page limit and no previous/next offset. Facets describe the whole category and count entries rather than underlying source rows.

`POST /api/preview-browser-demo` loads the bundled synthetic CSV/schema analysis without connecting to MongoDB.

Existing preview POST responses retain their first-100 sample for compatibility. The browser endpoint reads the full stored preview and does not reparse files, recalculate transformations, query MongoDB, modify accepted documents or change approval tokens. New previews replace the prior preview ID; stale/missing IDs return 404. Invalid parameters return 422, while error filters on a non-rejected category return 400.

## Limits and verification

Sessions still retain parsed/validated data in memory, with the existing 25 MiB upload, 25,000 source-record and one-hour session limits. Browsing scans the stored category for the requested filters; it is not a streaming ingestion or background indexing system. It does not raise schema/index preflight limits or provide subset imports.

Run `python3 -m pytest -q`. Tests cover all entries beyond 100, stable pages, source/error facets, same-error matching, nested/original/date/Unicode/long-value search, full filtered downloads, stale preview IDs, unchanged approvals and full import scope. The UI contract harness exercises real local APIs, the bundled demo and stale-response ordering. See `VERIFICATION.md` for actual results and unperformed checks.
