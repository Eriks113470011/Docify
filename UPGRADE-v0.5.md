# Docify V0.5: validate the destination before writing

Historical V0.5 instructions. For the current unique-index checks and separate approval controls, use [UPGRADE-v0.6.md](UPGRADE-v0.6.md).

V0.5 adds a read-only destination schema check to the existing comparison/review workflow. The update is based on merged V0.4 commit `7cf51ebe062aac35708bbaa24a32c504ce2ea6cd`.

## Install and start

Stop the running server. From your working project directory:

```bash
git fetch origin
git switch --track origin/codex/v0.5-validation-preflight
source .venv/bin/activate
python3 -m pip install -e '.[dev]'
python3 -m docify.cli serve --env-file .env
```

If the local branch already exists, use `git switch codex/v0.5-validation-preflight` instead. Keep your working `.env` and `docify_state/` directory. Saved pipelines/history need no migration. Refresh http://127.0.0.1:8000 completely with Command+Shift+R; the header should show **0.5**.

Native checking requires MongoDB 6.0+ with readable collection settings and access to the database-level read-only aggregation used for schema matching. An older/unsupported server, missing permissions or an unsupported validator is labeled **unavailable**. It is never silently counted as a pass.

Comparison sends complete planned document images to the configured MongoDB deployment for matching. It creates no temporary collection, index or business document, and does not change collection validators. Business document writes still require the existing two approvals.

## Main test: catch the GPA problem before any write

Use a **new collection `docify_demo.students_v05`** to keep the demo counts reproducible.

### 1. Import the original two students

1. Load **Try the merge demo**. Keep students as the main dataset, addresses as one object at `address`, and enrollments as an array at `enrollments`, with child identity `enrollment_id`.
2. Review/confirm mappings on all three dataset cards, approve the review, and validate. Expect 2 accepted main documents, 5 attached related rows and 1 unmatched enrollment.
3. Set database `docify_demo`, collection `students_v05`. Save the validated workflow as **V05 Students**.
4. Select **Compare with MongoDB**. On an empty collection, expect 2 new documents. The destination check should show **Schema check passed**, with 2 schema-checked documents, using the validator Docify would install for the new collection.
5. Before importing, Compass should still show no `students_v05` collection created by this comparison. Approve the database changes and write, then import. Expect 2 inserted students and a completed history entry with a passed destination-check summary.

If the destination check is unavailable, inspect the stated capability/permission reason. Resolve it to verify the native-check demo. The separate unchecked choice retains the earlier import behavior; it does not demonstrate native checking.

### 2. Add a GPA minimum to this isolated demo collection

In Compass's MongoDB shell, select the demo database:

```javascript
use docify_demo
```

Preserve the generated validator and add a minimum GPA of 3.0 to **students_v05 only**:

```javascript
{
  const docifyV05Info = db.getCollectionInfos({name: "students_v05"})[0];
  const docifyV05Validator = docifyV05Info.options.validator;
  docifyV05Validator.$jsonSchema.properties.gpa.minimum = 3.0;
  db.runCommand({
    collMod: "students_v05",
    validator: docifyV05Validator,
    validationLevel: "strict",
    validationAction: "error"
  });
}
```

This manual test setup requires permission for `collMod`. Docify itself never issues `collMod`. Ana's 3.8 and Sam's 3.2 satisfy the rule.

### 3. Compare the next batch

1. Load **Load next batch demo**. Choose **V05 Students**, select **Match uploaded files**, and verify `students_october.csv` fills the main student role.
2. Check column/type changes, acknowledge and apply. Review the loaded rules, approve and validate. Expect 3 accepted main documents and 1 unmatched enrollment. Jules's 2.9 passes the saved Docify conversion rules but violates the destination's new minimum.
3. Compare with `docify_demo.students_v05`.

| Comparison | Expected |
| --- | --- |
| New | 1: Jules (`00103`) |
| Changed | 1: Sam (`00102`), GPA 3.2 → 3.6 |
| Unchanged | 1: Ana (`00101`) |
| Schema-checked documents | 2: only planned writes |
| Blocking documents | 1: Jules |
| Overall destination check | **Import blocked by destination rules** |

Jules's explanation should show field `gpa`, expected `minimum: 3.0`, and reviewed value 2.9/type double. **Download destination check** contains the complete report. The ordinary full audit also includes it. The interface displays up to 100 affected documents; downloads retain every reported result.

The import button stays disabled even if the two normal approval boxes are selected. There is no unchecked option for a confirmed failure. The API also rejects an attempted import of this review, including a request that sets the unchecked flag.

Refresh Compass: it should still contain **2 students**, and Sam's GPA should still be **3.2**. Comparison has not partly applied Sam's update. This is the main difference from V0.4's late rejection behavior.

### 4. Correct the source and import

1. Copy `docify/static/pipeline_demo/students_october.csv` and change Jules's GPA from 2.9 to 3.1.
2. Upload that corrected CSV together with `home_addresses_october.json` and `course_enrollments_october.xlsx`.
3. Match/apply **V05 Students**, review and validate the new batch, then compare.
4. Expect the same 1 new / 1 changed / 1 unchanged counts and **Schema check passed**, with 2 checked, 0 blocking documents.
5. Approve both normal checkboxes and import. Expect **1 inserted, 1 modified, 1 unchanged**, with 3 students total.
6. The history entry should retain the passed check summary. Compare again: expect 3 unchanged, no planned writes and no documents revalidated or written by an approved repeat import.

## Additional checks

### Changed rules invalidate approval

After a passing comparison, change the test collection's GPA minimum again in Compass before importing. An attempted import must request a fresh comparison and perform no Docify document writes. This also covers a changed validation level/action, collation or a dropped/recreated collection with a different identity. Changes during a later write can still cause an ordinary rejection or partial result; retain the V0.4 history/recovery workflow.

### Existing fields and relationship removals

Updates are checked as complete post-images, including unrelated existing fields that Docify preserves, the metadata it writes, full replacement arrays and configured unsets. An optional object removed by a source snapshot can therefore be blocked if the destination now requires that object. A missing field in the incoming business document is not automatically treated as missing from the final stored document when an update preserves it.

For schema-checked updates, complete old images are re-read before writing. Conditional updates use MongoDB whole-document equality to detect later changes, including changes to preserved fields. These are comparison guards, not a transaction or byte-level lock; MongoDB's normal comparison semantics apply.

### Warning, moderate and disabled policies

- `validationAction: warn`: report violations as warnings and allow ordinary approval because the destination is configured to allow them. Do not label the check as a pass.
- `validationLevel: moderate`: check inserts and updates to currently valid documents; identify updates skipped because the existing document is already invalid.
- Validation off or no validator: show that no destination schema is enforced.
- Unchanged document: no write or schema revalidation is planned, even if the stored document is invalid under a newer rule.

### Unavailable checks

This release supports standalone `$jsonSchema` validators. Query/combined validators, unsupported servers, missing inspection/aggregation permissions, or resource limits produce an unavailable result with a reason.

The import button remains disabled until the user explicitly chooses **MongoDB could not check these rules. I choose to continue with destination validation unchecked**, in addition to the two normal approvals. The choice resets when a new comparison or destination is selected. History retains both the unavailable result and the explicit acknowledgement. This acknowledgement can never override a confirmed blocking violation.

The API equivalent is `confirm_unchecked_validation: true`. A new comparison is required after any failed import attempt because review tokens are consumed. The compatible legacy flat API path without a comparison retains its earlier behavior; the interface uses reviewed imports in both modes.

## Scope and limits

The full schema is evaluated by MongoDB. Field explanations are obtained with up to 64 smaller rule probes for common types, required properties, bounds, patterns, allowed values and related constraints. Some full-schema array/alternative/uncommon-rule failures have no isolated field explanation; they still block correctly. Received values in explanations come from the reviewed business document, not raw server error text or unrelated existing fields.

Commands contain up to 100 candidates and are budgeted below 14 MiB. Complete update-image reads are limited to 64 MiB. Guarded update payloads and a 30-second check budget are also bounded. Exceeded budgets are explicitly unavailable. The ten-minute approval window starts after the checks finish. Native checks and protected update reads use the primary.

Passing schema validation does not check other unique indexes, establish write permissions or prevent every later concurrency/network problem. MongoDB remains the final write-time authority. V0.4's persistent rejection downloads, partial results and uncertain-outcome handling remain available. Comparison alone does not create an import-history entry; attempted imports retain a compact check summary, not complete destination images or the full validator.

## Verification

```bash
python3 -m pytest -q
node --check docify/static/app.js
node --check docify/static/merge-ui.js
node --check docify/static/pipeline-ui.js
node --check docify/static/history-ui.js
node --check docify/static/preflight-ui.js
```

With a separate local server running, `node scripts/check_merge_ui.cjs` exercises the actual frontend scripts against local APIs, including blocked/unavailable gates and resetting unchecked acknowledgement. It does not write MongoDB documents and is not a visual browser check.

Opt-in tests use a dedicated development URI and create/drop only fresh random `docify_test_<id>` databases:

```bash
DOCIFY_TEST_MONGODB_URI='mongodb://127.0.0.1:27017' python3 -m pytest tests/test_preflight_integration.py -q
```

These native tests require MongoDB 6.0+ and cover block-before-writing, corrected-source imports, changed rules, complete retained-field images, literal values and moderate validation. See `VERIFICATION.md` for completed checks and the limits of the contract doubles used in the ordinary suite.
