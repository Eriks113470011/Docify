# Verification for Docify 0.4.0

Based on GitHub main commit `4c645c97a97ba48186749057fc82ae718d97f859` in `Eriks113470011/Docify`. The repository files were fetched at that commit and verified against their Git blob hashes before editing.

| Check | Result |
| --- | --- |
| Automated Python suite | 123 passed |
| Opt-in real MongoDB tests | 3 skipped; no dedicated test URI supplied |
| JavaScript syntax | All four application scripts passed `node --check` |
| Local API + frontend DOM-contract check | Passed; no MongoDB document writes |
| V0.4 partial-failure/corrected-source acceptance | Passed against a MongoDB contract double |
| History after a new Python process / discarded upload session | Passed |
| Python wheel build | Passed; 0.4.0 |
| Wheel modules and frontend assets | Verified byte-for-byte against the tested source |
| Git whitespace check | Passed |

## Repository baseline

The pushed V0.3 tests initially failed during collection because they imported `merge_data` from an absent `tests/test_merge.py`. The update adds that shared synthetic merge fixture and a ground-truth check. With the helper in place, 95 pre-V0.4 checks passed and two opt-in tests skipped before the new tests were added. Existing tests are retained. Each test now uses an isolated temporary state directory so test imports do not create or consume the developer's saved state.

## V0.4 checks

Journal checks cover atomic start/finish transactions, owner-only new-file permissions, metadata allowlisting, persistence, newest-first pagination, full downloads beyond the first 100 displayed rejections, identifier validation, clear storage errors, completed versus partial/failed/uncertain outcomes, and recovery of unfinished entries after a new process.

Write-error checks cover BSON type explanations, required fields, numeric bounds, nested array/object paths, safe fallback for absent/unsupported details, malformed details, depth/node/issue limits, truncating long display values without truncating downloaded documents, Extended JSON dates, and avoiding raw driver messages, descriptions, considered values and identifiers.

The API acceptance test saves/applies the student pipeline, compares the next batch, acknowledges Sam's update while rejecting Jules under a simulated minimum GPA rule, persists a partial run, and downloads the rejected reviewed document. The report survives deletion of its upload session. A corrected CSV is then uploaded through the actual multipart endpoint and matched/applied as a fresh batch. A fresh comparison/import inserts Jules without duplicating Ana or Sam, and both history entries remain.

Additional checks cover expired reviews recorded as blocked before any collection/index/document write, safe authentication failures, uncertain import-stage network outcomes, write-concern uncertainty without invented rejected records, an unavailable journal blocking connection/writes, a final history-save failure preserving an acknowledged MongoDB result with a warning, approval guards, history endpoint validation and journaling the compatible legacy flat import route.

`scripts/check_merge_ui.cjs` executes the real frontend scripts in a minimal DOM against a running local FastAPI server. It checks baseline/next-batch counts, saved role matching/application, comparison gating, retained conflict choices, flat-mode switching, history reads, rejection details/download links, uncertain counts and safe text rendering. No actual browser or MongoDB document writes are involved in that check.

## Remaining verification

The ordinary import tests use contract doubles, not a live MongoDB deployment. The three live tests require `DOCIFY_TEST_MONGODB_URI`; they create/drop only fresh random `docify_test_<id>` databases. The V0.4 live test covers a real destination minimum-GPA validator, one rejected student, persisted structured details/download and a corrected-source retry. It requires a MongoDB version supplying the supported validation details. Those live tests were not run, and no user Atlas cluster was written during development.

A rendered-browser/visual walkthrough was not completed. The DOM harness does not prove layout, every browser event or platform-specific rendering. `UPGRADE-v0.4.md` gives a manual browser/Compass walkthrough for the working deployment.

Imports remain independent batches rather than a transaction. Known rejections are exported; unknown acknowledgements and conditional-update conflicts are not assigned guessed record outcomes. The local journal is not a production job queue or a complete historical database revision store. One server worker must own a state directory.

One upstream Starlette/HTTPX test-client deprecation warning is emitted by the current environment; it does not affect the passing checks. The pre-existing tiny matching benchmark remains a synthetic regression aid, not a held-out accuracy or throughput result.
