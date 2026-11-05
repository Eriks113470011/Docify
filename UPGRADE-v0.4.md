# Upgrade and test Docify V0.4

This is the historical V0.4 walkthrough. On V0.5, supported destination schema violations are blocked during comparison, before writes. Use `UPGRADE-v0.5.md` to test that behavior.

V0.4 adds persistent import history, interpreted MongoDB validation errors and complete downloads of known rejected database writes. It is based on the application pushed at commit `4c645c97a97ba48186749057fc82ae718d97f859`.

## Install the update

Use the V0.4 branch for testing before merging the pull request:

```bash
git fetch origin
git switch --track origin/codex/v0.4-import-history
source .venv/bin/activate
python3 -m pip install -e '.[dev]'
python3 -m docify.cli serve --env-file .env
```

Stop the old server before starting the new one. Keep your working `.env` and virtual environment. `.env.example` is a template for new setups, not a replacement for your credentials. If the local branch already exists, use `git switch codex/v0.4-import-history`. After merging the PR, you can switch back to `main` and pull the merged update.

Open http://127.0.0.1:8000 and refresh completely with Command+Shift+R on your Mac. The version should be **0.4**, and the sidebar should include **Import history**. Previewing and viewing existing history work offline.

## Persistence

The first approved import creates `docify_state/history.sqlite3` in the directory where the server starts. Existing saved definitions stay under `docify_state/pipelines/`. An absolute `DOCIFY_STATE_DIR` in `.env` fixes the location of both. The history journal contains metadata, reported counts, interpreted rejection details and known rejected reviewed documents. Successful document values and server connection settings are not copied into the journal. Failed document values are retained locally for download; there is no automatic cleanup in this milestone.

Keep this state directory when upgrading or restarting and back it up if needed. The ignore rule added by V0.4 prevents newly untracked state files from being added by ordinary Git commands; it does not remove previously committed state. Uploaded sessions/comparisons still expire and reset on restart. Run a single server worker per state directory.

Historical imports made before V0.4 are not reconstructed. New approved attempts appear in history, including failures and unchanged-only imports.

## Main V0.4 test: one rejected student, then a corrected retry

Use a **new demo collection, `docify_demo.students_v04`**, for these steps.

### 1. Import the two-student baseline

1. Load **Try the merge demo**. Keep students as the main dataset, addresses as one `address` object, and enrollments as an `enrollments` array with child identity `enrollment_id`.
2. Review and confirm all three datasets' mappings. Approve the review and validate. Expect 2 accepted main documents, 5 attached rows and 1 unmatched enrollment.
3. Set database `docify_demo`, collection `students_v04`. Save the validated workflow as a new pipeline named **V04 Students**.
4. Compare with MongoDB. On an empty collection expect 2 new. Review, approve both checkboxes and import. Expect 2 inserted.
5. In **Import history**, open the latest entry. Expect **Completed**, 2 inserted, the correct destination and pipeline version. No failed-record download is offered for this successful run.

### 2. Add a validation rule in this isolated demo collection

In MongoDB Compass, select the `docify_demo` database and open its MongoDB shell. Run the following against **students_v04 only**. It preserves the existing generated validator and adds a GPA minimum of 3.0:

```javascript
use docify_demo
```

```javascript
{
  const docifyV04Info = db.getCollectionInfos({name: "students_v04"})[0];
  const docifyV04Validator = docifyV04Info.options.validator;
  docifyV04Validator.$jsonSchema.properties.gpa.minimum = 3.0;
  db.runCommand({
    collMod: "students_v04",
    validator: docifyV04Validator,
    validationLevel: "strict",
    validationAction: "error"
  });
}
```

The database account must have permission for `collMod` to run this manual demo. Docify itself never replaces an existing collection validator. Ana's 3.8 and Sam's 3.2 satisfy this rule.

### 3. Import the next batch

1. Load **Load next batch demo**, choose **V04 Students**, and select **Match uploaded files**.
2. Verify `students_october.csv` fills the main student role. Check column/type changes, acknowledge and apply the workflow.
3. Review/approve and validate. Expect 3 accepted main documents and 1 unmatched enrollment. Jules's GPA 2.9 passes the saved Docify conversion rules but violates this destination collection's new minimum.
4. Compare with the same collection. Expect 1 new, 1 changed and 1 unchanged. A read-only comparison does not simulate every destination validator or guarantee acceptance of a write.
5. Approve and import. Expect Sam updated, Ana skipped, and Jules rejected with MongoDB code 121. The collection remains at 2 students.
6. Open the new history entry. Expect **Partially completed**, 1 modified, 1 unchanged and 1 known rejection. On a server supplying the supported structured details, the failure should show field `gpa`, rule `minimum: 3.0`, and received value `2.9`/type `double`.
7. Download the failed database records. The JSON envelope should contain only Jules (`00103`), including his reviewed document, source location, code and interpreted issues. Dates use Extended JSON. Complete raw driver messages/operations are not included.

Some MongoDB versions or validator operators omit or structure error details differently. In that case Docify still reports code 121 and the rejected document, and explicitly states that field-level details are unavailable.

### 4. Correct the original source and retry

1. Make a copy of `docify/static/pipeline_demo/students_october.csv` and change Jules's GPA from `2.9` to `3.1`.
2. Upload that corrected CSV with `home_addresses_october.json` and `course_enrollments_october.xlsx`. Match/apply **V04 Students**, then review and validate the fresh batch.
3. Compare again. Expect 1 new, 0 changed and 2 unchanged. Sam's previous successful update remains.
4. Approve and import. Expect 1 inserted, 2 unchanged, and 3 students total.
5. History should show a new **Completed** run above the earlier partial run. Downloading the earlier failure should still show the original rejected GPA 2.9.
6. Compare/import once more. Expect 3 unchanged, 0 attempted document writes, and another completed history entry.

The download is diagnostic: it is not automatically replayed and does not replace review of the original source files.

### 5. Verify restart behavior

Stop and restart Docify from the same directory with the same settings. Refresh the browser. The saved pipeline, prior import entries and Jules's original failure download should remain available even though the upload session is gone. You can also view history without `MONGODB_URI` configured.

An entry left unfinished by a stopped server becomes **Interrupted** when the next server process opens history. Its actual database outcome is unknown until another comparison. Connection failures before writing are **Failed**; expired/stale reviews are **Blocked before writes**; write-stage network/acknowledgement problems are **Outcome uncertain**. Do not interpret zero known rejections as proof that an uncertain import succeeded or failed completely.

## Files changed

Runtime additions: `docify/history.py`, `docify/write_errors.py`, and `docify/static/history-ui.js`. The API and MongoDB adapter record outcomes and safe errors; the existing interface, styles, local API reference, version/package metadata and ignore rules are updated. `.env.example` is added for configuration reference.

The tests add journal, explanation and API acceptance coverage, isolate test state, and restore `tests/test_merge.py`, the shared helper absent from the pushed V0.3 repository. Without that helper, its existing comparison/pipeline tests could not be collected. The frontend contract check now exercises history and safe text rendering. README and verification notes describe the final behavior.

## Automated checks

```bash
python3 -m pytest -q
node --check docify/static/app.js
node --check docify/static/merge-ui.js
node --check docify/static/pipeline-ui.js
node --check docify/static/history-ui.js
```

With a separate running local Docify server, run `node scripts/check_merge_ui.cjs`. It uses synthetic bundled sources and does not write MongoDB documents. Live integration tests are opt-in using a dedicated `DOCIFY_TEST_MONGODB_URI`; see README. They write/drop only fresh randomly named test databases.

History tests use temporary state directories. Ordinary automated import tests use contract doubles. See `VERIFICATION.md` for the completed results and remaining live/browser checks.
