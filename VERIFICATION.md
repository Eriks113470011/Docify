# Verification for Docify 0.8.0

Based on merged V0.7 commit `07fcc4a448d47e24f13cbf1b06bd0432b792b982` in `Eriks113470011/Docify`. All 88 relevant baseline files were verified against the merged GitHub tree's Git blob hashes before implementation. Existing tracked Finder/state files were left unchanged.

| Check | Result |
| --- | --- |
| Python suite | 253 passed |
| Opt-in live MongoDB tests | 8 skipped; no dedicated test URI supplied |
| JavaScript syntax | All eight application scripts passed `node --check` |
| Frontend DOM-contract check against local APIs | Passed; no MongoDB deployment writes |
| Transfer into empty workspace | Passed through multipart/API with MongoDB client construction forbidden |
| Pipeline storage | Real SQLite; original history preserved, new copies at v1, failed-save rollback/retry |
| Wheel build | Passed; version 0.8.0 |
| Wheel application modules/assets | All 43 matched tested source byte-for-byte |
| Git whitespace check | Passed |

## Transfer contract and validation

Portable bundles round-trip schemas, mappings, relationships and role/header signatures while omitting local pipeline IDs/timestamps/history and runtime connection credentials. The reader accepts current bundles and retained V0.7 rule snapshots, explicitly labeling snapshots without transfer checksums. Saving always creates a new identity at v1 and preserves the source definition/history.

Structural validation reuses the existing merge engine with header-only, zero-row dataset objects. Tests reject inconsistent roles, duplicate headers, wrong mapping ownership, missing mapped headers/foreign keys, relationship destinations that overwrite main fields and unsupported source formats. Arbitrary file hints are metadata only; a test forbids file opening during preparation. Earlier approvals, ignored-upload references and record-specific conflict choices are reset, and role IDs are consistently canonicalized.

Strict file tests cover empty/invalid UTF-8/JSON, duplicate property names, non-finite/overflowed numbers, deep nesting, excessive file size, unexpected fields, unsupported format versions and checksum mismatches. Error responses do not echo raw file contents or injected private host/password strings. The checksum checks accidental configuration changes, not the file author's identity. A boundary test verifies the compact portable export fits the same byte limit enforced by its reader.

Pending reviews are bounded, expire after ten minutes and can be discarded. The oldest review is evicted when the cache is full. Matching fingerprints and explicit confirmation are required. Independent concurrent confirmation attempts produce one copy, with the others rejected as consumed; replay does not create additional copies. A failed save leaves the review retryable and rolls back the new snapshot.

## API acceptance

An exported bundle is moved into a fresh state directory with upload sessions cleared, MONGODB_URI removed and MongoDB client construction forbidden. Preview creates no pipeline database. Unconfirmed saving is rejected. Explicit local name/destination confirmation creates a new pipeline at v1, and switching back to the source directory shows its original definition unchanged.

Other API tests import a V0.7 v2 snapshot as a separate v1, preserve source history, validate explicit destination/request fields, reject attempts to pass an existing pipeline ID, enforce review expiry/discard/fingerprints, and verify safe storage-failure rollback/retry. Configuration copying does not invalidate unrelated active database comparisons.

A copied pipeline is matched/applied to the next-batch uploads through the existing endpoints. Direct document import without comparison is blocked. Normal validation/comparison and approvals then import through the MongoDB contract double, and import history references the copied pipeline's new identity at v1 with a retained rules export.

## Interface and package

The DOM-contract harness loads all eight real frontend scripts and calls a running local FastAPI server. It retains the previous schema/unique gates, pipeline version restore, history, safe text rendering and flat-mode tests. New checks download a portable file, upload/preview it, require initially empty local destination inputs and an acknowledgment, create a separate v1, reuse its roles on the next batch, and clear a stale transfer review after a 409 response. No real MongoDB documents are written.

The 0.8.0 wheel includes the transfer module and UI asset. All 43 packaged application files/assets match the tested source, and metadata reports version 0.8.0. The local API reference, README and upgrade guide describe the implemented transfer workflow, format, byte/review limits and manual acceptance steps.

## Limits and unperformed checks

A rendered-browser/visual walkthrough was not performed. The DOM harness does not prove layout or every browser event. Use `UPGRADE-v0.8.md` for the manual walkthrough.

All eight retained live MongoDB tests were skipped because no dedicated test URI was configured. No user Atlas deployment was written. The ordinary MongoDB checks use contract doubles and do not prove actual server semantics, connectivity or permissions. This update changes configuration transfer rather than MongoDB preflight/write semantics.

File previews remain in memory and disappear on restart; portable files contain one selected configuration, not full history or business data. Actual input drift, row validity, destination validators/indexes, write permissions and concurrent database changes still require the normal review/import path. Imported bundles do not authenticate an author, grant write approval or configure runtime connection credentials. Existing snapshot limits and local-server coordination constraints remain. Legacy flat API imports without comparison retain their previous behavior.

One upstream Starlette/HTTPX deprecation warning remains. Existing matching benchmarks are unchanged and remain synthetic regression aids rather than held-out accuracy or representative throughput evidence.
