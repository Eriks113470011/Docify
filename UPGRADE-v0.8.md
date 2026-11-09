# Docify V0.8: move pipeline rules between installations

Historical V0.8 walkthrough. For searchable/paginated previews and current upgrade commands, see [UPGRADE-v0.9.md](UPGRADE-v0.9.md).

V0.7 is merged into `main` at `07fcc4a448d47e24f13cbf1b06bd0432b792b982`. V0.8 adds portable pipeline files and a review-before-saving transfer workflow. A selected retained configuration can be downloaded on one installation and copied to another as a new pipeline at v1.

Portable files carry schemas, mappings, relationships, role/header signatures and a suggested destination. Runtime MongoDB credentials, uploaded records, local pipeline identity and version history are not transferred. The receiving installation uses its own environment and requires an explicit local destination.

## Install and start

Stop the server. From your existing project directory:

```bash
git fetch origin
git switch --track origin/codex/v0.8-portable-pipelines
source .venv/bin/activate
python3 -m pip install -e '.[dev]'
python3 -m docify.cli serve --env-file .env
```

If this local branch exists, use `git switch codex/v0.8-portable-pipelines`. Keep `.env` and the whole `docify_state/` directory. Refresh the browser with Command+Shift+R; the header should show **0.8**.

This release uses the V0.7 snapshot store without a database schema migration. Importing a configuration creates a separate saved pipeline; it does not replace an existing pipeline, apply rules to an upload or write MongoDB documents.

## Main test: export → review → copy → reuse

You can demonstrate the complete transfer flow in the same installation. Copy the downloaded JSON file to another installation to test actual portability.

### 1. Export an existing configuration

1. Load **Try the merge demo**, review/confirm mappings and relationships, approve and validate. Expect 2 accepted students.
2. Set database `docify_demo`, collection `students_v08_source`, name **V08 Students**, and save it as a new pipeline. No MongoDB import is needed.
3. Open **Pipeline versions**, select **V08 Students**, then v1. Choose **Download portable pipeline**.

The file has format `docify.pipeline`, format version 1, the exported source version, a `definition` and a SHA-256 checksum. The definition contains configuration only. The local pipeline ID, local timestamps and earlier snapshot history are omitted. Any retained version can be exported, including a historical one.

### 2. Review the file

1. Open **Transfer pipelines** from the sidebar.
2. Select the downloaded `.bundle.json` file and choose **Preview pipeline file**.
3. Expect **Transfer checksum verified**, the source version and 3 role summaries: one main role and two related roles.
4. Expand **Inspect the complete normalized rules** or download the reviewed rules. The displayed file destination should be `docify_demo.students_v08_source`.

No pipeline should be created by previewing alone. The local database and collection inputs intentionally start empty. Checking the acknowledgment alone should not enable saving until both destination fields are entered.

The checksum detects accidental changes to the configuration; it does not verify who created the file. Structural validation checks role identities, headers/mappings, main/foreign keys, relationship targets, schema types and supported formats using Docify's existing merge engine with zero source rows. Actual row validity, database rules and write permissions are checked later in the normal workflow.

### 3. Save a separate pipeline

Enter:

| Field | Value |
| --- | --- |
| New pipeline name | V08 Students Copy |
| Local database | docify_demo |
| Local collection | students_v08_copy |

Review the rules and chosen destination, check the acknowledgment, and choose **Save as new pipeline**.

Expect a new pipeline ID at **v1**. The source pipeline and its retained versions stay intact. If you exported source v3 or v7, the copy still starts at v1; this is a configuration copy, not a history restore. A successful file review can be confirmed only once. Replaying that confirmation returns 409 and creates no additional copy.

Imported mapping/review approvals and record-specific conflict choices are reset. The new pipeline is selected for future file matching, but it is not automatically applied to an existing upload. Other active pipelines' database comparisons remain associated with their original rules.

### 4. Reuse it on a new batch

1. Load **Load next batch demo**. Select **V08 Students Copy** in the merge workspace and choose **Match uploaded files**.
2. Check the file-role assignments and column/type changes, acknowledge and apply the workflow.
3. Review the loaded schemas, mappings and relationships, approve and validate. Expect 3 accepted students and 1 unmatched enrollment.
4. Confirm the destination is `docify_demo.students_v08_copy`. Compare with MongoDB. On this fresh collection, expect 3 new records and no changed/unchanged records.
5. Review the schema and unique-index checks, then approve the database changes and write. Import should insert 3 students.

The original destination is unaffected. Import history should reference the copied pipeline's new ID at v1. **Download pipeline rules used** should return its retained snapshot.

## V0.7 snapshot compatibility

The existing **Download selected rules** files are accepted too. Choose one in **Transfer pipelines**, preview it, and explicitly choose the copy's name/destination. The screen labels it a retained snapshot with **no transfer checksum**. Its old ID/version/timestamps are not reused for the new pipeline.

Use the transfer section for configuration files. The main source-file uploader remains for CSV/Excel/JSON business records. Import histories, failed-record downloads, native MongoDB exports and arbitrary JSON are not pipeline configurations.

## Additional acceptance checks

- Change a bundle's configuration without updating its checksum. Preview must reject it before creating a pipeline. Export the configuration again to obtain a valid file.
- Try invalid JSON, repeated JSON property names, non-finite numbers, unknown format versions or unexpected fields. They must be rejected with bounded explanations rather than echoing raw file contents.
- Try broken role/header mappings, invalid foreign keys, duplicate source headers or a relationship target that overwrites a main field. Structural validation must reject them.
- Change the selected file. The prior review and acknowledgment must clear. Editing the copy's name or destination resets the acknowledgment too.
- Leave a review for more than ten minutes, discard it or restart the server. Saving requires previewing again. Stale reviews return 409.
- Preview more than five files across tabs. The oldest pending review is evicted; its tab must preview again. No pipeline is saved by eviction.
- After a storage failure, the failed save must not leave a partially created pipeline. The retained review can be retried after the storage issue is fixed.
- Confirm copying works without `MONGODB_URI` and without upload sessions. MongoDB is needed only for later database comparison/import.
- Verify the V0.7 version/diff/restore screen and the V0.5/V0.6 database checks still work.

## Limits and storage

Files and normalized rule definitions are limited to 2 MiB. At most five pending file reviews are retained in memory, for ten minutes each; successful saves consume their review. These reviews disappear on restart. Accepted portable downloads use compact UTF-8 JSON so the exported file respects the same byte limit as the reader.

Saved copies use `pipelines.sqlite3` and the existing limits: 100 pipelines, 100 retained snapshots per pipeline and 2 MiB per stored snapshot. A file contains one selected configuration, not the source installation's complete state directory or import history. Saved definitions use current model validation; no file paths/URLs from role hints are opened and no scripts or plugins from the file are executed.

## API additions

| Method and path | Purpose |
| --- | --- |
| `GET /api/pipelines/{id}/versions/{version}/bundle` | Download a portable bundle for a retained configuration |
| `POST /api/pipeline-imports/preview` | Multipart field `file`; validate and stage a configuration review |
| `GET /api/pipeline-imports/{review_id}/export` | Download normalized reviewed rules as a bundle |
| `POST /api/pipeline-imports/{review_id}/confirm` | Save a separate pipeline after review |
| `DELETE /api/pipeline-imports/{review_id}` | Discard a pending review |

Confirmation body:

```json
{
  "name": "V08 Students Copy",
  "destination": {"database": "docify_demo", "collection": "students_v08_copy"},
  "fingerprint": "the-64-character-fingerprint-returned-by-preview",
  "confirm_rules": true
}
```

The name and destination are explicit request fields; neither an existing pipeline ID nor a version override is accepted. The response includes the new `pipeline` and instructions to match/review/validate/compare source data. Invalid files or unconfirmed requests return 400; invalid request fields 422; expired, mismatched or consumed reviews 409; unavailable storage 503.

The transfer checksum is SHA-256 over the definition encoded as canonical-for-this-format UTF-8 JSON: recursively sorted object keys, compact separators, unescaped Unicode, finite JSON numbers and array order preserved, using Python's JSON number serialization. It is an accidental-change check, not a digital signature or a claim of compatibility with other canonical JSON standards.

## Verification

```bash
python3 -m pytest -q
```

Tests cover a transfer into an empty state directory without MongoDB, V0.7 snapshots, retained original history, reset approvals, strict file/role validation, expiry/discard, concurrent/replayed confirmations, failed-save rollback/retry, and normal data review under the new pipeline identity. The UI contract check exercises real local endpoints for preview/copy and required local destination/acknowledgment. See `VERIFICATION.md` for actual results and unperformed checks.
