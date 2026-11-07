# Docify V0.7: retain, compare and restore pipeline rules

Historical V0.7 walkthrough. V0.8 adds portable files and accepts these retained-rule downloads through **Transfer pipelines**. Use [UPGRADE-v0.8.md](UPGRADE-v0.8.md) for current upgrade steps.

V0.7 is based on merged V0.6 commit `f3b933807decd065ff569c493408dcf58c7346f6`. Saving a new pipeline version now retains earlier snapshots. You can inspect changes, download the rules used for a historical import, and restore an earlier configuration as a new version.

Restoration changes saved schemas, mappings, relationships and the destination. It does not roll back or write MongoDB documents. Uploads still require review, validation, comparison and the existing write approvals.

## Install

Stop the running Docify server. From your existing project directory:

```bash
git fetch origin
git switch --track origin/codex/v0.7-pipeline-history
source .venv/bin/activate
python3 -m pip install -e '.[dev]'
python3 -m docify.cli serve --env-file .env
```

If the branch already exists locally, use `git switch codex/v0.7-pipeline-history`. Keep the working `.env` and the entire `docify_state/` directory. Refresh the browser with Command+Shift+R; the header should show **0.7**.

Existing JSON definitions are read without rewriting them. Their current version is retained in SQLite on the first subsequent save/restore. Versions overwritten by older releases cannot be reconstructed. No MongoDB connection is needed to inspect or restore pipeline history.

## Main test: v1 → v2 → restore v1 as v3

### 1. Save the original workflow

1. Load **Try the merge demo**.
2. Review the main student file, address object and enrollment array, confirm mappings, approve the review and validate. Expect 2 accepted students.
3. Set the destination to `docify_demo.students_v07`. Enter **V07 Students** and choose **Save validated workflow as new**. This creates v1; no import is needed.
4. Open **Pipeline versions** from the sidebar. Select **V07 Students**, then v1.

Expect the selected destination `docify_demo.students_v07`, 3 source roles and no configuration changes when comparing v1 with current v1. Download the selected rules. The restore control is unavailable for the current version.

### 2. Save changed rules as v2

Return to the main student dataset's schema editor. Find the `gpa` field and change `required` from false to true. Click **Apply this schema & refresh matches**, review the refreshed mappings, approve and validate again. Both original students have a GPA, so both remain accepted.

Change the pipeline name to **V07 Students Revised** and the comparison collection to `students_v07_revised`. Choose **Save new version**. Expect v2.

In **Pipeline versions**, refresh and select the pipeline, then select v1. Compare selected v1 → current v2. The changes should include:

| Configuration | Selected v1 | Current v2 |
| --- | --- | --- |
| Name | V07 Students | V07 Students Revised |
| Destination collection | students_v07 | students_v07_revised |
| Student GPA required | false | true |

Change paths use JSON pointers, such as `/destination/collection` and a path ending with `/required`. Stable role/field lists are compared at their matching positions; reordered or resized lists are shown as complete changed values. This preserves the meaning of ordered rules.

The screen shows up to 100 changed paths, shortening long values. **Download full comparison** includes every reported change and full values. **Download selected rules** returns the selected configuration snapshot, including its original version and timestamps.

### 3. Restore v1

With v1 selected, review its destination and changes. Check the restore acknowledgment and choose **Restore as new version**.

Expect:

- Current version becomes **v3**, annotated **restored from v1**.
- The name, destination and GPA requirement return to the v1 values.
- v1 and v2 remain available and unchanged.
- Comparing v1 with v3 shows no configuration changes; version numbers/timestamps are deliberately excluded from the configuration diff.
- Existing comparisons and exports for affected upload sessions are cleared. Import stays disabled until the restored workflow is applied and reviewed again.
- MongoDB documents and collection settings have not changed.

Select the pipeline in the merge workspace, **Match uploaded files**, check input changes and apply the restored current version. Review, validate and compare again before importing. If you import into the fresh test destination, import history should identify pipeline v3. Its **Download pipeline rules used** link should return the retained v3 snapshot.

### 4. Confirm persistence

Restart Docify using the same project/state directory. Pipeline versions should still show v3, v2 and v1 without uploading files again. Existing import history should remain available.

## Other acceptance checks

- Restore without the acknowledgment: the UI disables the button and the API rejects it.
- Two tabs load current v2. One restores v1 as v3. A restore from the stale tab using expected v2 must return HTTP 409; refresh before trying again. It must not create v4.
- Make a database comparison in another session using this pipeline, then restore it. The old comparison must not authorize an import. An unrelated pipeline's comparison remains usable.
- While an import using this pipeline is running in this server, changing or restoring its saved rules is blocked until the import finishes.
- Existing V0.6 JSON pipelines appear with their retained current version. If the old file was already v7, history starts at v7; it does not invent v1–v6. Saving once retains v7 and appends v8.
- Snapshot checksum failures return an unavailable-store error and block restoration. Checksums detect accidental snapshot changes; the local database is not a tamper-proof or externally signed audit log.
- Confirm V0.5 schema checks, V0.6 unique-index checks and independent unchecked choices still work after reapplying a restored pipeline.

## Persistence and limits

New snapshots are stored in `docify_state/pipelines.sqlite3`, separate from `history.sqlite3`. A save/restore transaction inserts a new version; existing snapshot rows are not updated or deleted by the application. Optimistic version checks and SQLite write transactions prevent concurrent saves on independent connections from overwriting each other's next version. A failed legacy migration/save rolls back both snapshot inserts together.

Original `docify_state/pipelines/<id>.json` files stay unchanged as legacy backups. Once a pipeline is updated under V0.7, SQLite is authoritative for that pipeline; its original JSON can show an older version. Preserve the entire state directory and stop the server before backing it up or moving it. Older releases cannot see new SQLite pipeline versions. Run one Docify server per state directory during imports; active-import coordination is local to the server process.

Limits: 100 pipelines, 100 retained snapshots per pipeline and 2 MiB per serialized snapshot. Limits reject the new save/restore without discarding retained versions. There is no automatic snapshot pruning in this release. At the retained-version limit, save a separate pipeline to continue. Saved definitions contain configuration and role/header signatures, not uploaded records, runtime database credentials or per-run conflict decisions.

Downloads are configuration snapshots for inspection. Use the version screen/API to restore them; uploading one as a source file is not a pipeline import workflow.

## API additions

| Method and path | Purpose |
| --- | --- |
| `GET /api/pipelines/{id}/versions?limit=50&offset=0` | List retained version metadata, current/earliest version and pagination |
| `GET /api/pipelines/{id}/versions/{version}` | Read one retained definition |
| `GET /api/pipelines/{id}/versions/{version}/export` | Download that definition |
| `GET /api/pipelines/{id}/diff?from_version=1&to_version=2` | Compare configuration; response samples 100 changes |
| Same diff path with `&download=true` | Download the complete comparison |
| `POST /api/pipelines/{id}/versions/{version}/restore` | Restore a prior snapshot as a new current version |

Restore body:

```json
{"expected_version": 2, "confirm_restore": true}
```

The response contains the newly numbered `pipeline`, `restored_from` and a message explaining the required fresh review. Missing versions return 404, stale expected versions 409, unconfirmed/current-version restores 400 and unavailable/corrupt storage 503. Existing pipeline-save and apply APIs keep their request shapes; saving now retains prior versions.

## Automated verification

```bash
python3 -m pytest -q
```

The V0.7 tests use real local SQLite for retention, rollback, concurrent version increments and persistence across a fresh process. API/UI checks cover diff/export/restore and stale approvals. Native MongoDB tests remain opt-in through `DOCIFY_TEST_MONGODB_URI`; no dedicated test URI was supplied for this update. See `VERIFICATION.md` for actual results and limits.
