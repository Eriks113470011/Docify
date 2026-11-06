# Verification for Docify 0.6.0

Based on merged V0.5 commit `f5fb91b105c41a109d3f9eed6faf59d0001bc1db` in `Eriks113470011/Docify`. All 76 relevant baseline files were checked against the merged GitHub tree's Git blob hashes before implementation. Existing tracked Finder/state files were left unchanged.

| Check | Result |
| --- | --- |
| Python suite | 198 passed |
| Opt-in live MongoDB tests | 8 skipped; no dedicated test URI supplied |
| JavaScript syntax | All six application scripts passed `node --check` |
| Frontend DOM-contract check against local APIs | Passed; no MongoDB document writes |
| Duplicate-email block/corrected-source acceptance | Passed through the API with contract doubles |
| Wheel build | Passed; version 0.6.0 |
| Wheel application modules/assets | Verified byte-for-byte against the tested source |
| Git whitespace check | Passed |

## Unique-index checks

The new tests exercise duplicates among incoming writes, conflicts against unrelated destination records, retaining a record's own unique value, compound combinations, numeric versus string keys, boolean/numeric distinction, null/missing fields, sparse membership and conservative existing array-element matches. A value held by another record is blocked even when that record would release it in the same batch, avoiding unordered-write dependencies.

Index creation tests inspect all existing record keys, including unrelated duplicate/missing keys outside the uploaded batch, and detect required-index name collisions. An equivalent full unique record-key index with a custom name is reused. Index metadata fingerprints preserve compound field order. Changed definitions invalidate the review before writes.

Unsupported partial filters, non-simple collations, dotted fields, planned arrays/objects and unavailable index metadata require an independent unchecked-index acknowledgment. Known conflicts remain blocking even when another index is unsupported. Bounded commands, planned-write/index counts, deadlines and MongoDB memory-limit failures become explicit unavailable outcomes. Private driver errors and unrelated stored values/IDs are not included in the public conflict report.

Complete planned post-images include preserved destination fields and relationship unsets. Native conflict queries run again before writing, catching an unrelated writer that claims a reviewed key after comparison. Full prior images are re-read and guarded even when the collection has no schema validator. Generated IDs used during checking are reused by the actual inserts. Primary read preferences, literal values, simple collation, bounded operation times and disabled disk spilling are checked in the generated command contract.

## API, history and interface

The API acceptance test uploads synthetic CSV data through the real multipart/analyze/preview endpoints. A duplicate-email comparison reports source rows, disables the reviewed import and produces full downloadable conflicts. A forged unchecked flag cannot bypass the known conflicts. A corrected upload/preview/comparison imports successfully. Compact passed/blocked summaries and the separate unchecked-index decision persist in local history, without copying successful business documents or native destination images into history.

Additional API tests cover independent schema/index approvals, missing native reviews, changed indexes before import, full exports/audits beyond the first 100 displayed conflicts, and invalidating prior approvals/exports when comparison fails. All existing V0.5 schema checks and V0.4 history/outcome tests remain. The older API test for unavailable aggregation now explicitly acknowledges both unavailable checks.

`scripts/check_merge_ui.cjs` loads all six real frontend scripts in a minimal DOM and calls a running local FastAPI server. It verifies saved roles, baseline/next-batch counts, history, both blocked/unavailable check gates, independent acknowledgments and destination reset, safe text rendering and flat-mode switching. It saves only synthetic local workflow configuration and never imports MongoDB documents.

## Native tests and limits

The ordinary suite uses synthetic contract doubles. Its small test-only schema/aggregation helpers are never imported by application code and do not establish real MongoDB semantics or Atlas connectivity. Application code delegates grouping, equality matching and JSON-schema matching to MongoDB.

Three new opt-in MongoDB 6.0+ integration tests cover actual scalar/compound sparse/null uniqueness, corrected imports, literal values, reuse of owner-named indexes, proposed-index duplicate detection and competing writers. They and the five retained live tests require `DOCIFY_TEST_MONGODB_URI`, create/drop only fresh `docify_test_<random id>` databases, and were skipped here. No user Atlas deployment was written during this update.

A rendered-browser/visual walkthrough was not performed. The DOM harness does not prove layout or every browser event. `UPGRADE-v0.6.md` supplies the browser/Compass acceptance walkthrough.

V0.6 supports a bounded subset of unique-index semantics. Unsupported checks require explicit acknowledgment and never count as passed. Subsequent index/data changes, write permissions and network failures can still affect imports. Full-document conditions use MongoDB comparison semantics rather than byte-level locks. Imports remain batches, not transactions, and late/uncertain outcome reporting remains necessary. The compatible legacy flat API import without a comparison runs neither preflight check.

One upstream Starlette/HTTPX deprecation warning remains. The existing synthetic matching benchmark is unchanged; it is a regression aid rather than held-out accuracy or representative throughput evidence.
