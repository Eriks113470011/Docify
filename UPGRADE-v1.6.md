# Docify V1.6: practical MongoDB workload benchmarks

This guide records the original V1.6 experiment. For current commands and the added CSV import baseline, use [UPGRADE-v1.6.1.md](UPGRADE-v1.6.1.md). V1.6.1 creates five controls, or ten cases with all five models; prepare new plans after upgrading.

V1.6 adds an experimental CLI pipeline that generates related data, runs the five frozen matching models, records explicit database-design decisions, loads isolated MongoDB collections, verifies every business fact and measures equivalent queries and mutations. The five candidates are gradient boosting, TF-IDF, TF-IDF plus rules, semantic and semantic plus rules. Existing model files work without retraining.

The physical planner is a new **shared rule policy**, not five independently trained database designers. Model identity never selects a layout. Correct mappings of the same data/workload should produce the same design; reports group identical physical designs and do not attribute their timing differences to learned-model quality. The resulting cost records can support a separately trained design selector later.

This is a controlled synthetic engineering benchmark, with a supplied three-entity catalog and independent target examples. It does not yet accept arbitrary real-world schemas or integrate learned models into the production review/import UI. The experimental bulk loader, SQL staging and correctness oracle are described separately from production ingestion.

## 1. Install the branch and dependencies

From your V1.6 checkout:

```bash
source .venv/bin/activate
python3 -m pip install -e '.[dev,models,semantic,benchmarks]'
python3 -m pytest -q
```

Keep your existing model/encoder directories and production settings. The benchmark **never reads `MONGODB_URI` or `.env`**. It uses its own `DOCIFY_BENCHMARK_URI`, defaulting to `mongodb://127.0.0.1:27018/?directConnection=true`. Only loopback targets without a selected application database are accepted in V1.6.

## 2. Start the dedicated benchmark server

Start Docker Desktop first, then run:

```bash
docker compose -f compose.benchmark.yaml up -d --wait
```

This uses a separately named volume and port, with a verified multi-platform image pinned by digest to MongoDB 7.0.48. It supports Apple Silicon and x86-64. The container has two CPUs, a 4 GiB memory limit and a 1 GiB WiredTiger cache. These are experimental settings; record changes before comparing runs. The existing application MongoDB service is separate.

The database runner creates fresh `docify_bench_v16_*` namespaces. It refuses existing generated names, checks an ownership token, and cleans up only its enumerated generated collections. It never calls database-wide drop. Add `--keep-databases` only when you want to inspect generated layouts in Compass; their names appear in `summary.json`. A killed/timed-out worker may leave a generated namespace, which the worker's `namespace.json` identifies for inspection. Do not target your production server.

## 3. First run: four layout controls, no model files required

Use this short native smoke check before the larger experiment:

```bash
ORT_DISABLE_TELEMETRY=1 python3 -m docify.cli database-suite \
  --rows 1000 \
  --workload student-read \
  --trials 1 --iterations 5 --warmups 1 \
  --confirm-benchmark-writes \
  --output benchmark-runs/db-v16-smoke-001
```

This checks the loader/query harness with four controls; it is not the five-model comparison. Open:

```bash
open benchmark-runs/db-v16-smoke-001/run-1000-student-read/report.html
```

The four controls are:

| Case | Layout and indexes | Purpose |
| --- | --- | --- |
| `baseline` | Separate students, courses, enrollments; mandatory `_id` indexes only | Straightforward import baseline |
| `layout-referenced` | Same separate collections with workload indexes | Isolate indexing effects |
| `layout-student-embedded` | Enrollment arrays in students; courses remain separate | Student-oriented layout control |
| `layout-course-embedded` | Enrollment arrays in courses; students remain separate | Course-oriented layout control |

All layouts retain students/courses without enrollments. They must preserve identical records, relationships and BSON business types. Array-size/cardinality limits can mark an embedded layout ineligible; it remains visible without a performance ranking.

## 4. Five-model practical pilot

This complete command uses your existing model filenames. It runs 1,000 enrollments with one fresh database trial and ten measured operations per query, after two warmups. The same deterministic parameter schedule is used in every case.

```bash
ORT_DISABLE_TELEMETRY=1 python3 -m docify.cli database-suite \
  --rows 1000 --workload student-read \
  --model model-runs/wdc-main-boosted-001/model.json \
  --model model-runs/wdc-v13-tfidf-002/model.json \
  --model model-runs/wdc-v13-combined-002/model.json \
  --model model-runs/wdc-v14-semantic-001/model.json \
  --model model-runs/wdc-v14-semantic-rules-001/model.json \
  --encoder model-runs/minilm-encoder-001 \
  --trials 1 --iterations 10 --warmups 2 \
  --confirm-benchmark-writes \
  --output benchmark-runs/db-v16-five-model-pilot-001
```

Open `benchmark-runs/db-v16-five-model-pilot-001/run-1000-student-read/report.html` and inspect the mapping decisions in `plan-1000-student-read/plan.json`. Expected clean-data behavior is that all five correct pipelines may select the same student-centered design. That is a valid finding, not a reason to assign different layouts to model names.

## 5. Repeated scaling experiment

After the pilot succeeds, run this full command. It evaluates 1,000, 10,000 and 100,000 logical enrollments, five fresh database trials per case, and 100 measured operations per query after ten warmups. All nine cases (four controls plus five models) run when their mappings and layouts are valid.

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
  --output benchmark-runs/db-v16-scaling-001
```

This can take substantial time. Close competing workloads and keep the laptop powered. One million enrollments is supported by the streaming/staging path but is **not a default**; first check disk/RAM and timing at 100,000. Staging files and reports are retained, while generated MongoDB collections are normally removed. The existing upload UI's record limits have not been raised.

The top-level `scale-results.csv` compares every size/workload/case. Each `run-<size>-<workload>` directory has detailed reports. Choose a new output suffix for another run; completed and failed outputs are never overwritten.

For additional access patterns, supply `--workload student-read course-read write-heavy` in a new suite. The input corpus is reused across these declared workloads. The shared policy chooses student embedding for transcript-heavy reads, course embedding for roster-heavy reads, and referenced enrollment documents for write-heavy workloads, falling back to references if the preferred embedded layout exceeds declared limits. These are explicit starting rules, not assertions that the measured selected design will always be fastest.

## What is generated and measured

`--rows` counts **enrollments**, not physical MongoDB documents. Student count is `max(20, rows // 5)`; course count is `max(10, floor(sqrt(rows) / 2))`. Report all three logical counts. All IDs, values and relationships are deterministic for a seed. `--distribution skewed` concentrates 60% of enrollments in one course. `--variant aliases` renames source headers while preserving facts and independently labeled mappings. The generator is deliberately simple and does not establish realism or real-data generalization.

Models see at most the first 64 rows per source and independently generated reference examples with a disjoint seed. Their original probabilities/thresholds are unchanged. A shared top-score, optional margin and target-collision policy constructs mappings; `--minimum-margin` defaults to zero and is frozen in the plan. Ground truth is used only after inference for audit/gating, and in a separately requested assisted experiment.

Default `--mapping-policy strict` blocks missing/incorrect required mappings before database writes. A failed model receives no query speed ranking. `--mapping-policy oracle-assisted` is a separate, clearly labeled experiment: it corrects mappings with synthetic truth and records the number of corrections. It measures downstream behavior after oracle correction, not automatic mapping success or human review time. Do not combine assisted/strict results as equivalent model outcomes.

### Operations and correctness

| Operation | Equivalent business result |
| --- | --- |
| `student_lookup` | Canonical student fields for a selected student |
| `transcript` | First 100 enrollments by ID, including course title, credits and department |
| `roster` | First 100 enrollments by ID, including student name, email and department |
| `term_summary` | Enrollment count and sum of grades by course department for a term |
| `grade_update` | Change one grade, verify the new state, then restore the original value |
| `enrollment_insert` | Add one enrollment, verify it, then remove it |

MongoDB commands differ by layout; their predicates, sort order, limits, projected facts and expected results do not. Write requests provide the enrollment, student and course IDs to every layout, as a caller with enrollment context would; finding an unknown parent from an enrollment ID alone is not part of this workload. Each read fully consumes its cursor. An independent SQLite relational oracle checks every result outside timing. Writes use acknowledged `w=1, j=true`; their state checks/restoration are outside operation timing. Every logical business record is reconstructed and hash/type/relationship checked before workloads and again after all writes are restored. Dropped rows, wrong parent placement, duplicate records, BSON type changes and query-result differences invalidate the trial.

Three operation mixes are frozen before measurements. Student-read weights are 20/60/5/5/5/5 in the operation order above; course-read swaps transcript/roster to 5/60; write-heavy uses 5/5/5/5/40/40. The weighted mean is an estimate from measured per-operation means, not a concurrent replay throughput result.

### Measurement boundaries

- Plan preparation records sample/profile work, each model's inference, SQL staging/full-truth audit and rule planning. That staging/audit is benchmark infrastructure, not a measurement of production GUI ingestion.
- Loading separately records document transformation, acknowledged MongoDB writes and index build time. Logical source rows/second avoid rewarding embedding just for producing fewer physical documents. Collection creation and data/index byte sizes are also recorded.
- Query/mutation reports contain raw latency samples, median, p95, mean and serial operation rates. Correctness checks, rollback, SQL oracle calls and `explain` are outside timings. `explain` is diagnostic because it bypasses the usual plan cache and its time is not normal client latency.
- Each fresh database trial runs in a fresh Python worker without an encoder session. Client current-RSS sampling includes native allocations. Server RSS is sampled through `serverStatus`; verified same-host CPU/I/O deltas are available when the mongod process can be identified, otherwise null. The storage engine and observed WiredTiger cache maximum are recorded when server diagnostics are available. Server counters include import, verification, queries and monitoring, not a single query. Privilege-limited diagnostics may be unavailable without invalidating correct workloads.
- Data is loaded and verified before queries and explicit warmups. These are **validation-warmed single-client workloads**, not cold-disk or concurrent stress tests. Server/OS caches persist, and the fixed resource sampler has overhead. Case/trial order is shuffled with the recorded seed; scale order follows the request. Match server version, CPU/RAM settings, write concern and batch size across comparisons.
- Workload indexing has a budget of three secondary indexes per design; each layout receives indexes on the relevant logical access predicates rather than arbitrary identical field paths. Fewer required indexes are allowed and their storage/write costs remain visible. Root `_id` indexes are mandatory. Referenced/indexed controls isolate benefits that otherwise could be incorrectly attributed to a learned matcher.
- Estimated break-even operation counts compare extra staging-inclusive setup with weighted operation-time savings. They exclude actual human review and are conditional estimates, not measured production amortization or statistical significance.

### Files to review

| File | Contents |
| --- | --- |
| `corpus-<size>/manifest.json` and CSV files | Pinned generator configuration, table hashes, source headers and logical counts |
| `plan-<size>-<workload>/plan.json` | Sealed model/source/code identities, raw mapping decisions, corrections, cardinalities, eligibility, selected layouts and index definitions |
| `run-*/summary.json` | All trial results, timing distributions, resources, query checks, storage, identical-design groups and baseline comparisons |
| `run-*/results.csv` | Pipeline-level mapping/preparation/loading/weighted-cost/storage/resource comparison |
| `run-*/queries.csv` | Per-operation median/p95 and baseline-relative median latency changes |
| `run-*/report.html` and `report.md` | Readable tables and interpretation limits |
| `run-*/workers/` | Per-trial requests, responses and logs, without URI credentials |
| `scale-results.csv` | Comparisons across requested sizes and workloads |
| `run-state.json` and `progress.json` | Completion, blocked pipelines, failure and partial-run evidence |

An identical-design group should not be presented as a query-performance winner among matching models: modest timing differences there reflect execution variation. Model benefits can instead appear in mapping correctness, abstentions, preparation time and required corrections. Layout controls measure physical design/index benefits. A trained design selector is future work that needs many independent workload/design/cost examples. All scales, seeds, header variants and skew settings share the `synthetic-school-v1` generator family. None is an independent real-data research holdout; keep this family grouped for cross-corpus claims. Within-generator development splits need an explicitly separate protocol.

## Native test options

With the dedicated Docker server running:

```bash
DOCIFY_TEST_BENCHMARK_URI='mongodb://127.0.0.1:27018/?directConnection=true' \
ORT_DISABLE_TELEMETRY=1 \
python3 -m pytest tests/test_workload_benchmark.py -q
```

The four opt-in native tests create only generated fixture namespaces and check all layouts, real query/write correctness, ownership refusal, retention, bad BSON types and a small size/workload matrix. Without this test URI or `DOCIFY_TEST_MONGOD` pointing to a local prepared binary, they are skipped. Ordinary tests never download a database. Existing Atlas/native application tests retain their separate opt-in settings.

To run the full suite with the prepared encoder, the four new native tests and the eight existing native application tests against this dedicated disposable server:

```bash
DOCIFY_TEST_BENCHMARK_URI='mongodb://127.0.0.1:27018/?directConnection=true' \
DOCIFY_TEST_MONGODB_URI='mongodb://127.0.0.1:27018/?directConnection=true' \
DOCIFY_TEST_ENCODER="$PWD/model-runs/minilm-encoder-001" \
ORT_DISABLE_TELEMETRY=1 \
python3 -m pytest -q
```

The current suite has 579 tests. Without native/encoder opt-ins, 13 are skipped; all enabled tests should pass. With all three variables above configured, the validation run passed all 579. The general application test URI is separate from the benchmark URI; use only this dedicated disposable server for both.

Stop the dedicated service when finished:

```bash
docker compose -f compose.benchmark.yaml down
```

See `VERIFICATION.md` for checks actually performed. The primary MongoDB references behind the methodology are [application workloads](https://www.mongodb.com/docs/manual/data-modeling/schema-design-process/identify-workload/), [embedding/reference tradeoffs](https://www.mongodb.com/docs/manual/data-modeling/best-practices/), [workload indexes](https://www.mongodb.com/docs/manual/data-modeling/schema-design-process/create-indexes/) and [explain semantics](https://www.mongodb.com/docs/manual/reference/explain-results/).
