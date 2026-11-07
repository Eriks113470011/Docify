# Docify V0.6: check unique indexes before importing

Historical V0.6 instructions. For retained pipeline versions and current upgrade steps, use [UPGRADE-v0.7.md](UPGRADE-v0.7.md).

V0.5 is merged into `main` at `f5fb91b105c41a109d3f9eed6faf59d0001bc1db`. V0.6 adds a separate read-only unique-index check to the existing schema check and reviewed import workflow.

## Install and start

Stop the running Docify server. From your project directory:

```bash
git fetch origin
git switch --track origin/codex/v0.6-unique-index-checks
source .venv/bin/activate
python3 -m pip install -e '.[dev]'
python3 -m docify.cli serve --env-file .env
```

If this local branch already exists, use `git switch codex/v0.6-unique-index-checks`. Keep your working `.env` and `docify_state/`. Saved pipelines and history need no migration. Refresh http://127.0.0.1:8000 with Command+Shift+R; the header should show **0.6**.

Native checking requires MongoDB 6.0+ and permission to inspect collection settings/indexes and read destination data. It sends planned documents/keys to the configured deployment. Comparison creates no collections, indexes, or documents and changes no validators.

## Main test: catch a duplicate email before any write

Use a **fresh collection `docify_demo.students_v06`** for these steps.

### 1. Import the original two students

1. Load **Try the merge demo**, review the mappings and relationships, approve the review, and validate. Expect 2 accepted students.
2. Choose database `docify_demo`, collection `students_v06`. Save the validated workflow as **V06 Students**.
3. **Compare with MongoDB**. Expect 2 new documents, a passed schema check and a passed unique-index check. Compass should still show no collection created by this comparison.
4. Approve the database changes and the MongoDB write, then import. Expect 2 inserted students.

If a check is unavailable, inspect its stated reason. Resolve it to demonstrate native checking; an unchecked import does not demonstrate that check.

### 2. Create a unique email index in this test collection

In Compass's MongoDB shell:

```javascript
use docify_demo
db.students_v06.createIndex({email: 1}, {unique: true, name: "email_unique_v06"})
```

This is manual test setup. Docify's comparison only reads the index definition.

### 3. Prepare an incoming email conflict

Copy these three bundled next-batch files into a separate test folder:

- `docify/static/pipeline_demo/students_october.csv`
- `docify/static/pipeline_demo/home_addresses_october.json`
- `docify/static/pipeline_demo/course_enrollments_october.xlsx`

In your copied CSV, change Jules's email from `jules@example.test` to `ana@example.test`. Leave Ana and Sam unchanged. The CSV should be:

```csv
Student ID,First Name,Last Name,Email,GPA
00101,Ana,Rivera,ana@example.test,3.8
00102,Sam,Chen,sam@example.test,3.6
00103,Jules,Patel,ana@example.test,2.9
```

Upload all three copied files, choose **Merge related files** if necessary, and select **V06 Students**. Match uploaded files, check input changes, acknowledge and apply the saved workflow. Review and validate the loaded rules.

Compare with `docify_demo.students_v06`:

| Review | Expected |
| --- | --- |
| New | 1: Jules (`00103`) |
| Changed | 1: Sam (`00102`), GPA 3.2 → 3.6 |
| Unchanged | 1: Ana (`00101`) |
| Schema check | Passed, if you have not added extra destination rules |
| Unique-index check | Blocked: Jules's email is held by Ana |
| Source detail | `students_october.csv`, Jules's CSV row |
| Import button | Disabled, even after the ordinary approvals |
| Database changes | None: still 2 students, Sam still has GPA 3.2 |

Download the unique-index check. It identifies the incoming key, source, index and fields without exporting unrelated destination values or document IDs. Comparison alone does not create an import-history entry. A blocked API import attempt is recorded as blocked before writes.

### 4. Correct and import

Restore Jules's email to `jules@example.test` in your copied CSV. Upload the three files again, reapply **V06 Students**, validate and compare.

Expect a passed unique-index check. Approve and import: **1 inserted, 1 modified, 1 unchanged**. Compass should show 3 students, Sam's GPA 3.6 and Jules's distinct email. Import history should retain the unique-index status and counts.

### 5. Recheck a competing writer

On a separate fresh test run, compare a valid batch, then create an unrelated destination record using one of its new email values before clicking import. The pre-write recheck must block the stale review, even though the competing record's business key was absent from the upload. Compare again to see the conflict details.

Changes after the final recheck can still cause MongoDB error 11000. Existing partial/uncertain outcome handling remains necessary; imports are not transactions.

## Additional acceptance checks

- Give two planned new/changed records the same email. Both source rows should be reported. An unchanged uploaded record holding that email is found through the destination check.
- Update a student's GPA while retaining that student's own email. This must pass; a record does not conflict with itself.
- Create a compound unique index on identifier-style top-level scalar fields. Uniqueness applies to the combination. A regular index treats missing/null keys as null; a sparse index skips a document only if all indexed fields are absent. Explicit null remains indexed.
- Use an existing full unique record-key index with a custom name. Docify reuses it instead of trying to create an equivalent index under the default name.
- In an isolated collection without the required record-key index, add two unrelated records with the same record key (or two missing/null record keys). Comparison must block the proposed index build before any writes, including when those records are outside the upload.
- Change an index definition after comparison. Import should return HTTP 409 and require a fresh comparison before any index or document writes.
- Test a partial unique index, a non-simple collation, dotted index fields, or an array/object planned index value. The check should say unavailable and explain the unsupported case. The separate **unique indexes unchecked** acknowledgment is required; acknowledging an unavailable schema check does not authorize unchecked indexes. A known conflict in another supported index still blocks import.
- Change the destination or revalidate. Both unchecked choices and the database review should reset. Check these controls in both flat and merge modes.
- Compare a batch with no business changes. No document writes or index creation should occur, and the unique check should say no writes planned.

V0.6 deliberately blocks taking a value that another record currently holds, even if that other record would release it in this same batch. Release it in a separate import and compare again. This avoids depending on unordered batch execution order.

## API changes and limits

Comparison adds `unique_validation`, including `status`, `checked_indexes`, `planned_documents`, `conflicts`, `issues`, `unchecked_indexes`, `can_import` and `requires_unchecked_confirmation`. Responses sample 100 issues; the full change review, audit and `/api/sessions/{session_id}/export/{preview_id}/unique_validation` retain all reported issues.

Reviewed import accepts `confirm_unchecked_indexes`, independently of `confirm_unchecked_validation`. Both default to false. Known conflicts cannot be bypassed by either flag. The interface requires both checks and a fresh comparison in flat and merge modes. The compatible legacy flat API import without a comparison remains available and does not run these checks.

Supported: ascending/descending single or compound indexes on identifier-style top-level strings, finite numbers, booleans, dates, ObjectIds and null/missing values, with simple collation; ordinary sparse membership; enforced `prepareUnique` definitions. Existing array-element matches are conservatively blocked. Partial filters, dotted fields, planned arrays/objects and uncommon BSON values, special index types, non-simple collations, insufficient inspection/read permissions and exceeded budgets remain explicitly unchecked.

Limits: 1,000 planned writes, 32 unique/proposed indexes, 128 total index definitions/1 MiB metadata, 14 MiB commands, 64 MiB full update-image reads and a 30-second check budget, with bounded server operations. Oversized or unsupported checks require explicit acknowledgment instead of claiming a pass. A record-key index build may scan the full collection; it remains subject to these time/memory limits. Comparison uses `allowDiskUse: false`.

The pre-write check repeats index metadata and native conflict queries. Complete update images used for index checking are re-read and guarded with MongoDB whole-document equality, including preserved fields. This uses MongoDB comparison semantics, not a byte-level lock. Later concurrent changes, permissions and network failures can still affect the actual writes.

## Automated checks

```bash
python3 -m pytest -q
```

Optional native tests create/drop only random disposable `docify_test_<id>` databases. Point them at a dedicated MongoDB 6.0+ test deployment:

```bash
DOCIFY_TEST_MONGODB_URI='your-dedicated-test-uri' python3 -m pytest tests/test_unique_integration.py -q
```

The default suite uses synthetic MongoDB contract fixtures. It does not establish actual server semantics. See `VERIFICATION.md` for checks performed for this update.
