# Docify V1.6.1: CSV import and Compass comparison

This update adds a fifth control, `csv-import`, to every new practical database benchmark. With all five frozen models, there are **ten cases per size/workload**. It does not change matching models or the shared physical-design selection rules.

| Case | Stored data and indexes | Comparison |
| --- | --- | --- |
| `csv-import` | One collection per source CSV; original headers; generated ObjectIds; explicit String/Int32 values; only default `_id` indexes; no validators | Ordinary typed CSV import shape |
| `baseline` | Separate canonical collections; business identifiers stored as `_id`; only default `_id` indexes | Canonical identifier/validation conventions |
| `layout-referenced` | Canonical references with workload indexes | Effect of secondary indexes |
| `layout-student-embedded` | Enrollments embedded in students with workload indexes | Student-centered physical design |
| `layout-course-embedded` | Enrollments embedded in courses with workload indexes | Course-centered physical design |
| Five `model-*` cases | Existing frozen column matchers followed by the shared rule planner | Mapping and selected-design pipeline |

The new control reads the actual pinned CSV files. Its read/write commands search and join on business-ID fields, rather than assuming a student ID equals the generated `_id`. Aliased CSV headers are retained and resolved by an explicit evaluation adapter, not by a learned matcher. All controls must preserve identical complete business facts, types and relationships and produce identical query/mutation results.

**Measurement boundary:** automated CSV loading measures this Python CSV importer, including parsing, declared type conversion, ObjectId generation and acknowledged writes. It does not measure Compass GUI import speed, default type inference or user effort. An optional manual Compass parity check below verifies the imported stored structure and facts. Wrong inferred types are reported as a correctness failure; they do not become a misleading fast result.

## Install and start MongoDB

From your local Docify checkout, switch to this branch without merging releases:

```bash
git fetch origin
git switch codex/v1.6.1-compass-baseline
git pull --ff-only origin codex/v1.6.1-compass-baseline
source .venv/bin/activate
python3 -m pip install -e '.[dev,models,semantic,benchmarks]'
docker compose -f compose.benchmark.yaml up -d --wait
```

The benchmark uses `DOCIFY_BENCHMARK_URI`, defaulting to `mongodb://127.0.0.1:27018/?directConnection=true`. It never reads `.env` or `MONGODB_URI`, accepts loopback servers only and writes only to generated owned `docify_bench_v16_*` namespaces. The prefix is retained for compatibility with existing cleanup guards. Each automated trial has fresh collections; automatic cleanup removes only enumerated owned collections.

Prepare **new output directories and plans** after upgrading. Plan format is now version 2 and implementation hashes changed. Existing V1.6 reports remain readable; do not replay old sealed plans or mix timing samples from separate runs. Existing model/encoder files need no retraining.

## First run: five controls

```bash
ORT_DISABLE_TELEMETRY=1 python3 -m docify.cli database-suite \
  --rows 1000 --workload student-read \
  --trials 1 --iterations 5 --warmups 1 \
  --confirm-benchmark-writes \
  --output benchmark-runs/db-v161-csv-smoke-001

open benchmark-runs/db-v161-csv-smoke-001/run-1000-student-read/report.html
```

All five control cases should pass. Inspect `csv-import` and the new **Weighted improvement vs CSV** column. Positive improvement means lower latency than the CSV control; negative means slower. Per-operation tables also retain the comparison against the business-ID `baseline` so ordinary identifier/index benefits stay visible. The CSV and business-ID controls also differ in schema validation and, for alias data, header normalization; their difference is not a causal estimate of identifiers alone. Break-even estimates include benchmark staging/audit preparation, exclude human review and do not establish production amortization.

The terminal now prints both source enrollment count and measured operations per query. `--rows 1000` means 1,000 enrollments, plus associated students/courses. `--iterations 5` means five measured repetitions of each of six operations, not five source records.

## Five-model scaling benchmark

Run the complete comparison at **1,000, 10,000 and 100,000 enrollments**:

```bash
ORT_DISABLE_TELEMETRY=1 python3 -m docify.cli database-suite \
  --rows 1000 10000 100000 \
  --workload student-read \
  --model model-runs/wdc-main-boosted-001/model.json \
  --model model-runs/wdc-v13-tfidf-002/model.json \
  --model model-runs/wdc-v13-combined-002/model.json \
  --model model-runs/wdc-v14-semantic-001/model.json \
  --model model-runs/wdc-v14-semantic-rules-001/model.json \
  --encoder model-runs/minilm-encoder-001 \
  --trials 5 --iterations 100 --warmups 10 \
  --confirm-benchmark-writes \
  --output benchmark-runs/db-v161-csv-scaling-001
```

This schedules 150 fresh database trials if all ten cases are eligible and correctly mapped. It measures 90,000 logical operations, plus warmups, correctness reads and write restoration. Unindexed joins can be slow; keep the machine powered and competing workloads closed. Timeouts invalidate a run rather than publish partial speed rankings. Do not increase resource/timeout settings for just one case; freeze the same settings for the whole rerun.

Reports:

```bash
open benchmark-runs/db-v161-csv-scaling-001/run-1000-student-read/report.html
open benchmark-runs/db-v161-csv-scaling-001/run-10000-student-read/report.html
open benchmark-runs/db-v161-csv-scaling-001/run-100000-student-read/report.html
```

Each run also contains `summary.json`, `results.csv`, `queries.csv`, trial samples and logs. Root `scale-results.csv` combines all sizes. Share the HTML reports for an initial review; JSON/CSV contain unrounded samples, means and trial details for analysis. Timings are validation-warmed, single-client operations, with SQL checks, write restoration and explain diagnostics outside query timing. The existing pinned Docker resources and `w=1, j=true` writes remain unchanged.

Optional subsequent workloads use `--workload student-read course-read write-heavy` in a fresh output directory. New scales, seeds and variants remain the same synthetic family and are not independent research holdouts. All five matchers may still select the same layout; query noise within identical design hashes is not a learned-design advantage. Cost-based design selection remains separate future work.

## Optional: check an actual manual Compass import

This step checks whether data imported by you matches the automated CSV control. It creates an empty disposable namespace and prints its name and the exact file/type instructions. It never targets an existing application database.

After the smoke benchmark above:

```bash
python3 -m docify.cli prepare-compass-import \
  --manifest benchmark-runs/db-v161-csv-smoke-001/corpus-1000/manifest.json \
  --confirm-benchmark-writes \
  --output benchmark-runs/compass-v161-session-001

open benchmark-runs/compass-v161-session-001/IMPORT.md
```

In Compass:

1. Connect to the same dedicated benchmark server at `mongodb://127.0.0.1:27018/?directConnection=true`.
2. Open the generated database printed by the command. Leave `__docify_benchmark_owner` unchanged.
3. Import the three listed CSVs once each into the existing empty `students`, `courses` and `enrollments` collections using **Add Data → Import JSON or CSV file**.
4. Keep all source headers and fields. Use **String** for identifiers/text and BSON **Int32** for `credits` and `grade`. For alias variants, follow `IMPORT.md` for the corresponding names. If Compass initially infers different types, record that observation before correcting the import settings; do not present corrected types as untouched defaults.
5. Let Compass generate `_id` values. Add no custom indexes, validators, extra fields or collections.

Then run the read-only parity check:

```bash
python3 -m docify.cli check-compass-import \
  --session benchmark-runs/compass-v161-session-001/session.json \
  --output benchmark-runs/compass-v161-check-001
```

Optional `--compass-version` and `--type-notes` record your observations as user-reported metadata. A passing check requires every record, identifier, relationship, source field and BSON type to match, only the default `_id` indexes, and ordinary collections without validators. It also executes the four read operations against the independent SQL oracle with three parameter sets each. No database writes, timing samples or client-provenance claims are made by this command. Concurrent edits are outside this single-user check protocol.

To remove the manual import after inspection:

```bash
python3 -m docify.cli cleanup-compass-import \
  --session benchmark-runs/compass-v161-session-001/session.json \
  --confirm-benchmark-writes
```

Cleanup checks the generated namespace, ownership token and collection inventory. It refuses changed ownership or unexpected collections and never calls database-wide drop. The sealed session file is written before collection creation so interrupted setup remains identifiable. Avoid importing twice into the same collections; duplicate business IDs invalidate the check even though the generated ObjectIds differ.

## Tests

```bash
DOCIFY_TEST_BENCHMARK_URI='mongodb://127.0.0.1:27018/?directConnection=true' \
ORT_DISABLE_TELEMETRY=1 \
python3 -m pytest tests/test_workload_benchmark.py -q
```

To enable the existing application MongoDB tests and real encoder smoke as well:

```bash
DOCIFY_TEST_BENCHMARK_URI='mongodb://127.0.0.1:27018/?directConnection=true' \
DOCIFY_TEST_MONGODB_URI='mongodb://127.0.0.1:27018/?directConnection=true' \
DOCIFY_TEST_ENCODER="$PWD/model-runs/minilm-encoder-001" \
ORT_DISABLE_TELEMETRY=1 \
python3 -m pytest -q
```

See `VERIFICATION.md` for the actual checks performed on this update. The supported manual workflow follows [MongoDB's Compass import documentation](https://www.mongodb.com/docs/compass/import-export/); it does not assume that Compass optimizes physical layouts or selects workload indexes.
