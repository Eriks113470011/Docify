# Verification for Docify 0.5.0

Based on merged V0.4 commit `7cf51ebe062aac35708bbaa24a32c504ce2ea6cd` in `Eriks113470011/Docify`. The 68 relevant local source files were verified against the current GitHub tree's Git blob hashes before the V0.5 worktree was created. The unchanged V0.4 baseline passed 123 tests with 3 opt-in live tests skipped in this environment.

| Check | Result |
| --- | --- |
| Python suite | 158 passed |
| Opt-in live MongoDB tests | 5 skipped; no dedicated test URI supplied |
| JavaScript syntax | All five application scripts passed `node --check` |
| Frontend DOM-contract check against local APIs | Passed; no MongoDB document writes |
| V0.5 block-before-writing/corrected-source acceptance | Passed with contract doubles |
| Wheel build | Passed; version 0.5.0 |
| New wheel modules/assets | Verified byte-for-byte against the tested source |
| Git whitespace check | Passed |

## New checks

The native-check orchestration tests cover full proposed documents, generated insert IDs reused in writes, existing validators, no test-collection/index/document writes during comparison, retaining fields outside Docify's mappings, configured relationship removals/unsets, full-schema alternatives without misleading field explanations, reserved metadata, literal values, collation forwarding and primary reads. Diagnostic schemas are evaluated through the generated aggregation contract; application code does not implement an approximate Python validator.

Policy checks cover changed validators, level/action, collation and collection identity. Data guards cover edits to preserved fields before import and a full-document conditional-update miss after preflight. Resource checks cover command/protected-update size, full-image read limits, batching and deadline exhaustion. Unsupported metadata/aggregation/combined validators require explicit unchecked acknowledgement; known violations cannot be overridden. Operational authentication/network errors do not silently become a pass. Prepared writes are rechecked before use.

Validation-mode checks cover `warn`, `moderate` updates to already invalid versus previously valid documents, disabled validation, absent validators and unchanged-only batches. Full native schema matching determines the result even when diagnostic probes cannot isolate a field. Display values are taken from reviewed business documents, not raw server errors or private destination images.

The API acceptance test loads the saved student pipeline and exposes a destination GPA minimum of 3.0. Comparison reports Jules as blocking, and even a forged unchecked acknowledgement cannot import that review. Sam's GPA remains 3.2 and no index/collection/document writes occur. A corrected CSV is uploaded through the actual multipart endpoint, then matched/applied, validated and compared afresh. The import inserts Jules, updates Sam and skips Ana. History retains compact passed/blocked summaries and the unchecked decision when applicable. Comparison alone creates no history entry.

Additional API tests cover changed rules before import, unavailable checks and explicit continuation, private error handling, invalidating an old approval after a comparison failure, full downloads/audits beyond the first 100 displayed affected documents, failed protected-image rereads, flat workflow checks and clearing stale reports/approvals after saving a workflow.

`scripts/check_merge_ui.cjs` loads all five real frontend scripts in a minimal DOM and calls the running local FastAPI API. It verifies saved roles, baseline/next-batch counts, history, blocked destination checks, unavailable-check acknowledgement and reset, approval gates, safe text rendering and flat-mode switching. It saves only synthetic local pipeline configuration and never imports MongoDB documents.

## Native integration tests and limits

The ordinary suite uses contract doubles. The small test-only schema matcher exists only to exercise orchestration and generated command shapes; it is not equivalent to MongoDB and is never imported by application code. Passing these tests does not prove that a live MongoDB server accepts every command or document.

Five live checks require `DOCIFY_TEST_MONGODB_URI` and create/drop only fresh `docify_test_<random id>` databases. Two new MongoDB 6.0+ checks exercise the real `$documents`/`$jsonSchema` pipelines, no collection creation during comparison, block-before-writing, changed policies, corrected-source imports, complete retained-field images, literal values and moderate semantics. The retained history integration test uses an explicitly acknowledged combined validator to keep testing late server rejection reporting. No live tests were run and no user Atlas cluster was written during generation.

A rendered-browser/visual walkthrough was not performed. The DOM harness does not prove layout or all browser events. `UPGRADE-v0.5.md` supplies the manual browser/Compass acceptance steps.

Preflight supports standalone `$jsonSchema` validators with explicit resource limits. Other unique indexes, write permissions, network failures and changes after rechecking can still affect writes. Whole-document conditions use MongoDB comparison semantics, not a byte-level lock. Imports remain batches rather than a transaction. Unsupported checks must be acknowledged explicitly; known blocking failures cannot be bypassed. The compatible legacy flat API path without comparison remains outside the reviewed preflight flow.

All existing V0.4 tests remain, including persistence, interrupted/uncertain outcomes, safe late rejection reporting, full known-rejection exports and the corrected-source retry. One upstream Starlette/HTTPX deprecation warning remains; it does not affect the passing tests. The existing synthetic matching benchmark is unchanged and remains a regression aid rather than held-out accuracy or throughput evidence.
