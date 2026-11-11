# Verification for Docify 0.9.0

Based on merged V0.8 commit `0c6b791f4b14143a43b1ef6b51405f2d9900c78a` in `Eriks113470011/Docify`. All 93 relevant baseline files were verified against the merged GitHub tree's Git blob hashes before implementation. Existing tracked Finder/state files were preserved.

| Check | Result |
| --- | --- |
| Python suite | 279 passed |
| Opt-in live MongoDB tests | 8 skipped; no dedicated test URI supplied |
| JavaScript syntax | All nine application scripts passed `node --check` |
| Frontend DOM-contract check against local APIs | Passed; no MongoDB deployment writes |
| Large preview demo | 150 accepted, 4 rejected, 1 duplicate across two synthetic CSV files |
| Filter/import-scope acceptance | One visible match still compares/imports the full 150 accepted documents through contract doubles |
| Wheel build | Passed; version 0.9.0 |
| Wheel application modules/assets | All 48 matched tested source byte-for-byte, including demo files |
| Git whitespace check | Passed |

## Browser queries

Unit tests traverse all 137 entries in stable pages beyond the initial 100, clamp out-of-range offsets and verify that full matching-entry downloads are independent of page size. Literal search covers case folding, Unicode, leading-zero keys, dates, booleans, nested and original values, source labels and strings beyond a short display-sized prefix. Regex-looking input is treated literally.

Source facets use each entry's primary source rather than every related-source reference in its provenance. Field/code facets count an entry once per field/code and describe the whole category. Combining an error field and code requires one error containing both; different errors cannot accidentally satisfy the pair. Empty categories and invalid query/page limits are explicit. Deep equality checks confirm queries/downloads leave stored previews unchanged.

## API acceptance and import scope

The packaged large preview demo is analyzed through the real API and validated with the preset schema. Its accepted initial POST sample has 100 entries while the stored preview has 150. Paging and searching find entries after the first 100, and a filtered attachment includes all matches. Full original exports still contain the complete accepted batch.

API checks cover primary-source filters, score-required rejections, exact duplicates, merge unmatched entries and assembled merge rejections with partial documents/original values. Browsing is tested with MongoDB client construction forbidden. Stale preview IDs fail after revalidation or session deletion, while the new ID remains usable.

After a comparison, filtering the browser to one record preserves the saved review and accepted documents. The actual reviewed-import endpoint still attempts/inserts all 150 accepted records through the existing MongoDB contract double. A separate test installs a blocking destination rule in that double: hiding records with a filter cannot bypass the full 150-record schema block, even with an unchecked flag. No new subset-write behavior is introduced.

## Interface, demo and packaging

The DOM-contract harness loads all nine real scripts against a running local FastAPI API. It searches/filter-downloads a merge preview, holds an older response while selecting another category, releases the older response and verifies that it cannot overwrite the newer view. It exercises the bundled large demo, 25-item pages, records after 100, rejection field/code filters, duplicates, validator mode and full-batch import labels. Existing schema/unique approval gates, pipeline version/transfer flows, history and safe text rendering remain covered.

The 0.9.0 wheel includes the new query module, browser script and three large-demo CSV/schema assets. All 48 application files/assets match tested source; package metadata reports version 0.9.0. The README, local API reference and `UPGRADE-v0.9.md` describe query semantics, diagnostic counts and the read-only filter scope.

## Limits and unperformed checks

A rendered-browser/visual walkthrough was not performed. The DOM harness does not prove layout or every browser event. The upgrade guide supplies a manual walkthrough.

All eight retained live MongoDB tests were skipped without a dedicated test URI. No user Atlas deployment was written. MongoDB contract tests do not establish actual server semantics, connectivity or permissions. This update adds stored-preview browsing rather than changing MongoDB adapters or preflight semantics.

Parsed/validated data remains in memory with the existing upload/session/record limits. Queries scan stored categories; pagination is not streaming ingestion or a throughput guarantee. The default preview POST remains a first-100 sample for compatibility. Conflict-resolution, database-report and import-history sampling keep their existing full-download paths. Filters affect the view only; database comparison and import remain full-preview operations. Legacy flat API imports without comparison retain their prior behavior.

One upstream Starlette/HTTPX deprecation warning remains. Existing synthetic matching benchmarks are unchanged and are regression aids rather than held-out accuracy or representative throughput evidence.
