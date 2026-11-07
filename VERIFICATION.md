# Verification for Docify 0.7.0

Based on merged V0.6 commit `f3b933807decd065ff569c493408dcf58c7346f6` in `Eriks113470011/Docify`. All 83 relevant baseline files were verified against the merged GitHub tree's Git blob hashes before implementation. Existing tracked Finder/state files were left unchanged.

| Check | Result |
| --- | --- |
| Python suite | 218 passed |
| Opt-in live MongoDB tests | 8 skipped; no dedicated test URI supplied |
| JavaScript syntax | All seven application scripts passed `node --check` |
| Frontend DOM-contract check against local APIs | Passed; no MongoDB deployment writes |
| Pipeline storage tests | Real local SQLite; retention, rollback, independent connections, fresh-process persistence |
| API restore acceptance | v1 → v2 → restored v3, retained snapshots, stale reviews and fresh approved import with contract doubles |
| Wheel build | Passed; version 0.7.0 |
| Wheel application modules/assets | Verified byte-for-byte against the tested source |
| Git whitespace check | Passed |

## Real SQLite persistence

The new tests use actual SQLite files and separate connections. Saving v2 retains v1; restoring v1 creates v3 and leaves both earlier snapshots unchanged. Canonical serialized snapshots have SHA-256 checksums. A corrupted snapshot blocks its read/restore without advancing the current head. Configuration comparison excludes identity/version/timestamps while reporting changed names, destinations and field rules.

Existing JSON heads remain readable without creating a SQLite database or rewriting their files. The first update inserts the legacy head and new snapshot in one transaction. A simulated I/O failure between the inserts rolls both back, leaving the legacy file and current version usable. Old overwritten versions are reported as unavailable rather than reconstructed. Listing combines migrated and legacy pipelines without duplicate IDs.

Independent concurrent connections compete to restore from the same expected current version: exactly one creates the next version and the others receive a stale-version conflict. A fresh Python process reads the retained head and complete version count from disk. Limits reject additional snapshots without discarding existing ones. Pagination, invalid identifiers, missing versions and private corruption/storage errors are exercised.

These are application-level retained snapshots, not a tamper-proof audit database. Checksums detect accidental snapshot changes; an owner with direct database access can modify both payloads and checksums.

## API acceptance

Real FastAPI endpoints save, inspect, compare, export and restore configurations. The standalone history/restore test clears all upload sessions and makes any attempt to construct a MongoDB client fail; the complete workflow still succeeds. Restoration restores the earlier destination and requires an explicit acknowledgment and expected current version.

Restoring invalidates all affected in-memory comparison tokens and their schema/index/change exports. Old previews require reapplication of the restored current workflow; an unrelated pipeline's comparison remains usable. An active import using the pipeline in the same server blocks rule changes. A fresh application/validation/comparison then imports using the restored version through the existing MongoDB contract double, and import history references that retained version. The preexisting stale-pipeline test still passes.

A configuration with more than 100 changed field aliases exercises sampled API responses and full comparison downloads. Snapshot exports contain saved configuration without uploaded student rows or runtime MongoDB credentials. Integrity failures return safe 503 responses. Missing versions, invalid requests, unconfirmed restores and stale version numbers have explicit error statuses.

## Interface and packaging

`scripts/check_merge_ui.cjs` loads all seven real frontend scripts in a minimal DOM and calls a running local API. It saves v1 and v2, displays the selected-version diff, verifies the restore acknowledgment gate, restores v1 as v3, checks rule exports and clears old approvals. It also retains the earlier pipeline matching, merge counts, schema/unique gates, independent unchecked acknowledgments, import history, safe text rendering and flat-mode checks. It writes synthetic local configuration only.

The 0.7.0 wheel includes the new pipeline store and history script; all packaged application files/assets are checked against their source bytes. Local API documentation, the README and `UPGRADE-v0.7.md` describe the actual version/restore contracts, storage migration and manual acceptance steps.

## Limits and unperformed checks

A rendered-browser/visual walkthrough was not performed. The DOM harness does not establish layout or every browser event. Use the upgrade guide for the manual browser walkthrough.

All eight retained live MongoDB tests were skipped because no dedicated test URI was configured. This update makes no MongoDB schema/index/preflight changes, and no user Atlas deployment was written. The ordinary MongoDB tests still use contract doubles; they do not prove actual server semantics, connectivity or permissions.

Upload previews and approval tokens remain in memory; complete immutable review-plan storage and resumable imports are not added. Restoration changes saved configuration, including its destination, and never rolls back MongoDB data. Cross-connection snapshot increments are transactional; active-import coordination remains local to a server process. Use one server per state directory during imports. Legacy flat API imports without comparison retain their prior behavior. Later concurrent database writes, partial outcomes and uncertain acknowledgments still require a fresh comparison.

One upstream Starlette/HTTPX deprecation warning remains. Existing synthetic matching benchmarks are unchanged and remain regression aids rather than held-out accuracy or representative throughput evidence.
