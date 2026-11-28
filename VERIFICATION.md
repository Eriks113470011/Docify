# Verification for Docify 1.6.1

This update is based on V1.6 commit `49a626b550b5bd29de889fcdb7eac71feb950d21`, tree `699ba233f11d473fee550df58735fcfcbdb2c458`. Its draft is stacked on the still-open V1.6 branch; neither V1.5 nor V1.6 is merged by this update. Publication preserves the remote base tree, including legacy entries absent from the local checkout. Data, frozen models, encoder files, generated plans, leases and reports remain outside source control.

## Checks performed for this update

| Check | Result |
| --- | --- |
| Full suite with both native MongoDB test settings and real encoder | **597 passed, zero skipped** on final code |
| Default suite without native/encoder opt-ins | 575 passed, 22 expected skips |
| Practical benchmark tests | 66 total, including 13 native tests; 18 tests added in this update |
| Real five-model scaling check | All ten cases passed at 1,000, 10,000 and 100,000 enrollments; 30 fresh database trials |
| Mapping/correctness | All five frozen models mapped 13/13 columns with no oracle corrections; exact full-fact, parameter and operation-result parity across all cases |
| CSV control | Streams actual pinned source CSVs, retains clean/aliased headers, creates ObjectIds and uses only default indexes without validators |
| Manual import check | Independently populated CSV fixtures passed read-only parity checks; wrong types/IDs, duplicate IDs, missing parents, extra fields/indexes and validators rejected |
| Read-only behavior | Document/index write methods forbidden during successful manual parity verification |
| Native cleanup | All generated owned trial and fixture collections removed; token/namespace guards retained |
| Console progress | Source row count and workload shown separately from per-operation repetitions |
| JavaScript syntax | All nine scripts passed |
| Guide commands | All nine complete Bash blocks also pass zsh syntax checks |
| Wheel | Metadata 1.6.1; all 76 application modules/assets byte-identical to source |
| Extracted-wheel MongoDB check | All five controls passed on 1,000 enrollments outside the checkout, including the new CSV arm |
| Compatibility | Existing frozen matching, generator and mapping modules retain their bytes; no retraining or production writer changes |
| Git whitespace | Passed |

The final native suite passed in 69.40 seconds on this host. One upstream AnyIO/pytest deprecation warning remains. Native checks use the SHA-256-verified MongoDB 7.0.48 vendor binary described below, private random TCP loopback ports and a 256 MiB WiredTiger cache. Servers are stopped afterward. The pinned Docker Compose configuration is unchanged; these host checks are not performance measurements of the user's Docker/Mac environment.

The scale check uses one trial, two measured repetitions and one warmup per operation. It is a correctness/scale check, not the recommended five-trial/100-repetition performance study. Each worker verifies all facts before measurement and after mutation restoration. The installed-wheel check uses one measured repetition plus one warmup per operation. No latency winner or statistical improvement is inferred from these shared-host runs.

**Compass boundary:** no actual Compass GUI automation or importer timing was performed here. Native manual-import fixtures use an independent CSV DictReader plus PyMongo inserts to simulate the stored data. User-facing commands reserve disposable empty collections and audit a subsequent user import without database writes. The automated `csv-import` arm reproduces a declared typed stored shape; explicit String/Int32 types are not assumed to be Compass's untouched inference defaults. CSV versus canonical baseline also differs in validators and header/identifier conventions, so their difference is not an isolated causal identifier effect.

New plans use format version 2 and include the added control and implementation identities. Previous sealed plans require regeneration; completed HTML/JSON/CSV reports remain intact. All five matchers still use the same rule planner. Cost-based physical design selection and independent real-data validation remain future work.

---

# Historical verification for Docify 1.6.0

V1.6 is based on the reviewed V1.5 branch at GitHub commit `20998851c497f09f372b280f4a63f270117ff779`, tree `afad775bd4f0ec19bb8aeb2ae1eae25cb92eb3f3`. V1.5 PR #12 is still open, so the V1.6 draft is stacked on that branch rather than merging either release automatically. The remote base-tree overlay preserves all legacy entries absent from the local checkout. Raw datasets, encoder files, learned heads, generated staging databases and experiment outputs are excluded from publication.

## Checks actually performed

| Check | Result |
| --- | --- |
| Full Python suite with both native test URI opt-ins and prepared real encoder | **579 passed, zero skipped** |
| Default Python suite without native/encoder opt-ins | 566 passed, 13 skipped |
| New practical benchmark tests | 48 included in the full total; four require real MongoDB |
| Existing native application tests | All eight passed against a private disposable MongoDB process |
| JavaScript syntax | All nine scripts passed |
| Local API/DOM harness | Passed with synthetic preview data; no database deployment writes |
| Real frozen five-model native pilot | All five models and all four controls passed at 1,000, 10,000 and 100,000 enrollments |
| Final pilot counts | 27 fresh database trials; six operations per case, two measured operations and one warmup per operation |
| Native data/result audit | Complete fact/type/relationship reconstruction before queries and after write restoration; equivalent result/parameter hashes across all layouts/models |
| Namespace cleanup audit | All generated benchmark and test fixture namespaces were cleaned |
| Sealed planning and invalid-input tests | Hash/path/case population changes, malformed data, unsafe URI targets and invalid budgets rejected |
| Mapping tests | Real models in experiments; deliberate wrong-score doubles only in unit tests for abstention/collision/assisted correction contracts |
| Ownership and interruption handling | Changed ownership refuses cleanup; retention and timeout/failed-state behavior tested |
| Guide commands | All nine shell blocks pass Bash and zsh syntax checks; both full model commands contain exactly the five declared candidates |
| Image identity | Official MongoDB 7.0.48 multi-platform image/tag verified for Linux amd64 and arm64; digest pinned in compose.benchmark.yaml |
| Wheel metadata/source | Version 1.6.0; all 75 application modules/assets match tested source bytes |
| Extracted-wheel native pilot | All five frozen models and four controls passed at 1,000 enrollments outside the source checkout |
| Git whitespace check | Passed |

The complete native run explicitly supplies `DOCIFY_TEST_BENCHMARK_URI`, `DOCIFY_TEST_MONGODB_URI`, `DOCIFY_TEST_ENCODER` and `ORT_DISABLE_TELEMETRY=1`. Default skips are eight existing native application tests, four new native benchmark tests and one real-encoder smoke test. Ordinary tests never download an encoder/database or use a production URI. One upstream AnyIO/pytest deprecation warning remains. No rendered-browser walkthrough or Atlas benchmark was performed.

## Native runtime and package evidence

Native verification uses the vendor's MongoDB **7.0.48**, downloaded from the official release manifest and SHA-256 checked before extracting only the `mongod` executable. Archive SHA-256: `0412c4e1fad0ae2bb6503ba79c5bdcbd71b09c8a71e04f9173f28d40d101916b`. MongoDB git version: `6937736f0539a5d4c8edb2970255b9369cb385a5`.

The hosted workspace has no Docker engine. A MongoDB 8.0 binary could not initialize its CPU discovery in this environment. The supported MongoDB 7.0 binary initially failed while opening its default Unix listener; the documented `--nounixsocket` option resolved startup, and all completed native checks use TCP loopback with that setting. No privileged tracing, namespace change or access-control override was used. Docker Compose execution itself remains to be checked on the user's machine, although its exact image is verified and its server version/options match the native tests apart from the explicitly different resource limits.

Validation host: Linux x86-64, Python 3.12.14, PyMongo 4.20.2, NumPy 2.3.5, ONNX Runtime 1.32.0 and tokenizers 0.23.3. Native servers bind random loopback ports, use private temporary data directories and a 256 MiB WiredTiger cache, and are stopped after verification. The compose service separately pins a two-CPU, 4 GiB container with a 1 GiB WiredTiger cache on port 27018. Server version, observed engine/cache size, write concern and measurement settings are recorded; native figures must not be treated as measurements of that Docker configuration or of the user's Mac.

The final extracted wheel runs from outside the checkout with its own `PYTHONPATH`; its isolated child workers also import the wheel. It loads the existing five frozen model artifacts and verified local MiniLM encoder, creates its own fresh corpus/plan, runs actual MongoDB operations, validates results and cleans only generated collections. It does not substitute mocks for the database or the encoder.

## Actual five-model scale check

The final clean, uniform, seed-42 student-read experiment has these logical populations:

| Enrollments | Students | Courses | Runnable cases | Model mapping outcomes |
| ---: | ---: | ---: | ---: | --- |
| 1,000 | 200 | 15 | 9 | All five: 13/13 correct, no corrections |
| 10,000 | 2,000 | 50 | 9 | All five: 13/13 correct, no corrections |
| 100,000 | 20,000 | 158 | 9 | All five: 13/13 correct, no corrections |

Each size runs a minimal-index referenced baseline, three workload-indexed layout controls, and five model pipelines. Across all nine cases at each size, full canonical fact hashes match, query parameters/results match, timed mutation outcomes match and the final database state returns to the original source facts. Every worker's namespace record and cleanup status are retained locally. The final scale check has one fresh trial and two measured operations per query after one warmup; an earlier developmental scale check also ran five measured operations per query. These are load/correctness checks, not the five-trial/100-operation experiment recommended for the user's performance study. One million enrollments is accepted by declared streaming/staging budgets but was not natively exercised in this verification.

For this clean schema, all five models and the student-embedded layout control share exactly the same physical design hash. This is expected: the models recover the same facts and one shared workload/cardinality policy selects the same layout and indexes. Small timing differences within that group are not evidence that one matching model independently designed a faster database. The measured model preparation costs, mapping outcomes, blocked cases on other inputs, and separate physical-layout/index controls are the appropriate distinctions.

Full native tests separately cover student-read and write-heavy matrix runs, all three physical layouts, course roster/transcript/term result equivalence, grade changes and enrollment insertion/restoration. Handcrafted mapping errors test raw rejection versus explicitly oracle-assisted correction. A tight embedded-child budget tests ineligible layouts and fallback to referenced documents.

## Measurement and scientific limits

- Current learners remain **column matchers**, not physical-design predictors. V1.6 adds one documented, non-trained rule planner, and does not assign layouts based on model name or observed test latency. It uses the declared workload and actual staged cardinalities; children exceeding the recorded array/document budget make embedding ineligible. Plans and implementation/source/model/staging identities are sealed and rechecked.
- This is an experimental **synthetic CLI pipeline**, not the production review/import UI. Every source has a supplied entity role/canonical schema and independent reference examples from a different seed. It does not infer arbitrary entity types or foreign keys in unfamiliar real-world files. All scale/seed/header/skew variants belong to one `synthetic-school-v1` generator family, not independent research corpora.
- Strict mapping requires all logical facts and types to survive. Invalid required mappings are blocked before database writes, and do not receive a speed ranking based on fewer imported rows. Optional oracle-assisted corrections are counted explicitly; they represent neither automatic model success nor measured human effort.
- Input generation uses streaming CSV. SQLite staging validates full typed facts/keys/relationships independently of MongoDB layout compilation; its time is reported as staging/truth-audit overhead. It is not pure production transformation time. Model inference, planner work, document generation, acknowledged writes, collection creation and index building are separate fields.
- Reference controls separate layout effects from indexing effects. All designs share a maximum of three secondary indexes and the same logical access requirements, rather than arbitrary equal field paths. Mandatory root `_id` indexes remain. Data/index bytes and physical document counts are recorded, while import throughput uses logical source rows so embedding is not rewarded solely for reducing physical document count.
- Query timing fully consumes returned cursors. SQL oracle comparison, mutation state checks/restoration, `explain` and full-data verification are outside query timings. Query sort, limit, projection and selected parameters are identical in business meaning across layouts. Write parameters include the known student/course/enrollment IDs for every design; parent discovery from an enrollment ID alone is outside this workload. `explain` is a separate diagnostic because it bypasses the ordinary plan cache.
- Workloads are **validation-warmed, single-client measurements**. Databases are loaded and fully verified before warmups; server/OS caches are not flushed. Case/trial order is shuffled by recorded seed and scale order follows the request. Per-query raw samples, median/p95 and serial rates are retained. A weighted mean estimates the declared operation mix; it is not concurrent throughput.
- Each database trial has a fresh client worker without an encoder session. Its current RSS includes native client allocations and staging/query activity. Per-model preparation RAM is not measured in isolated workers. Whole-mongod RSS sampling and verified same-host CPU/I/O cover loading, checks and workloads and can include other clients/monitoring. Docker may prevent same-host CPU/I/O identification; unavailable values remain null. Sampling can miss peaks.
- Load/verification work ran on a shared development host with other checks during portions of the run. No reported validation-host timings establish a controlled speedup or statistical significance. Use the documented five fresh trials and 100 operations per query on an otherwise idle fixed-resource server before drawing performance conclusions.
- Namespace ownership and loopback-only targeting are practical protections, not authorization to use production servers. Fresh random `docify_bench_v16_*` names are never reused; cleanup checks the token and allowed collections and never invokes database-wide drop. A namespace lease is written before claims so interrupted workers can be inspected. Timeouts/interruptions may leave a generated namespace and a failed run, never a final success summary.
- Best observed candidate layouts are descriptive comparison results, not held-out design-model selection. Training a design ranker, evaluating independent real corpora, production integration, concurrent workloads, cold-cache behavior and human review costs remain separate research work.

The frozen WDC/NASDAQ matching and conversion experiments remain available through their existing commands and prior guides. No feature-fingerprint source used by the existing model artifacts changed in V1.6. The production MongoDB writer's only change is a docstring clarifying the separate experimental benchmark writer.
