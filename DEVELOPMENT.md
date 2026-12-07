# Development path

V1.11 removes example controls from the normal workspace. Historical fixture API routes are development-only: set `DOCIFY_ENABLE_DEMOS=1` explicitly when following older walkthroughs. Tests enable this flag only inside isolated fixtures; normal startup disables these routes. See [UPGRADE-v1.11.md](UPGRADE-v1.11.md) for current acceptance checks.

## Milestone 1: complete foundation

The current implementation provides a real path from supported files to a reviewed import plan, validated documents, traceable rejection reports, and a PyMongo writer. The local review interface, CLI, synthetic fixtures, and tests make that path reproducible.

Its architecture keeps parsers, inference, transformation, and database writes separate. Parsers retain original values; inference only suggests decisions; the transformation engine requires an approved schema and explicit mappings; only the MongoDB adapter writes. Import consumes the exact saved preview, rather than recalculating transformations after review.

## Milestone 2: verify the database demonstration

1. Start a local MongoDB instance or use a development Atlas database.
2. Run the opt-in live integration test.
3. Import the student demo through the review interface.
4. Query all five accepted IDs, boolean active statuses, and numeric GPA values.
5. Repeat the same import and verify the count stays five.
6. Add a new source with an unknown header and a conflicting type; show how review and rejection prevent silent conversion.

Live database verification requires a MongoDB server and is intentionally distinct from the contract test double. Never use a production collection for the classroom demo.

## Milestone 3: strengthen the research contribution

Create a manually labeled corpus from at least three distinct domains. Include typos, synonyms, unrelated fields with similar names, missing columns, dirty values, numeric identifiers, mixed date orders, nested inputs, and schema drift. Include real uncertainty; aliases already encoded in Docify should not dominate the evaluation.

Split the corpus by source into development/tuning and frozen evaluation sets before tuning weights or thresholds. Compare normalized exact-name matching, name-only fuzzy matching, aliases plus names, and the full hybrid method. Keep target schemas, input files, and ground truth fixed across methods.

Measure field mapping accuracy, unmapped-field accuracy, precision and coverage of high-score suggestions, human corrections, and type-inference accuracy. For conversion quality, label expected values and explicitly count silent conversion errors separately from safely rejected values. Report the actual numerator and denominator for every metric. An identity-preserving output can matter more than a high mapping score.

Benchmark representative small, medium, and large datasets separately from the tiny regression fixture. Measure wall time, records per second, and process peak RSS, including parsing and conversion. The current `tracemalloc` figure only tracks Python allocations for a tiny test and does not substitute for process memory measurements.

## Milestone 4: broaden ingestion and review

- Read an existing MongoDB validator and sample collection profiles without changing data.
- Add configurable conflict handling: reject, merge nonconflicting fields, or explicitly choose a source.
- Support nested target documents, typed array elements, composite keys, and Decimal128.
- Persist immutable review plans and audit records, with schema versions and resumable jobs.
- Stream records and bound memory rather than retaining complete sessions.
- Add authentication and destination access control before a shared deployment.
- Evaluate an optional LLM only after the deterministic baseline is frozen; log its suggestions and require the same review gates.

PDF/OCR, XML, and other adapters should follow after the core inference and reconciliation method has credible evaluation results.

## V0.7: configuration history

Pipeline saves now retain immutable application snapshots, expose configuration diffs, and restore earlier rules as new versions. Local SQLite transactions protect version increments and legacy-head migration. This covers saved workflow configuration; upload previews and approval tokens remain in memory. Persisting complete immutable review plans, resumable jobs and broader evaluation remain future work. Restoration does not undo database writes.

## V0.8: portable configurations

Retained configurations can be exported as versioned JSON bundles and reviewed/copied into a fresh local identity. Existing rule snapshots are accepted without claiming a transfer checksum. Header-only validation reuses the merge engine, while real input drift, row conversion and destination compatibility still require the normal review path. Copying rules neither transfers source data/history nor authorizes document writes.

## V0.9: inspect complete preview categories

Stored preview categories expose read-only search/filter/pagination and full matching-entry downloads. Rejection diagnostics and a synthetic large demo make batch issues inspectable beyond the initial 100-entry sample. Filters never select writes, mutate accepted documents or consume database approvals. Pagination does not change the in-memory architecture or ingestion/preflight limits; streaming, persistent review plans and broader evaluation remain future work.

## V1.0: measure the deterministic baseline

The offline evaluation command now supports hashed corpus manifests, source-family split checks, complete field/row labels, four comparable mapping methods, type metrics, oracle-mapped conversion checks, labeled candidate exports and fresh-worker timing/RSS. Synthetic multi-domain fixtures verify the tool; no real-data accuracy or trained model is claimed. See `UPGRADE-v1.0.md` for the protocol and `RESEARCH.md` for the sequence: independently labeled real sources, dedicated development MongoDB verification, then model experiments with separate train/development/final-test source families. Multi-file assembly evaluation, learned-model training, streaming and persistent review plans remain future work.

## V1.1: train and compare classical field matchers offline

Optional scikit-learn training fits logistic regression and gradient-boosted trees on the existing four candidate signals. JSON export checks fitted/portable prediction parity; its bounded runtime needs no scikit-learn or pickle. Train-only fitting, development-only threshold selection and cross-manifest provenance checks protect the experiment boundary. Frozen evaluation compares four rule controls and reports both oracle and predicted-mapping conversion, including records blocked by collisions. Synthetic fixtures verify tooling; the real NASDAQ pilot remains a development baseline. The production matcher and database write path retain their existing behavior. See `UPGRADE-v1.1.md` for commands and the limits of these results.

## V1.2: labeled WDC column-pair experiments

The local T2D-SM-WH adapter pins an original ZIP without extracting its paths, preserves raw header/index identity and scores only explicitly annotated pairs. Separate pair-model artifacts fit train labels and choose development-F1 thresholds; all-target ranking and unknown proposal counts accompany six-method comparisons. Exact byte overlap across source/target roles blocks evaluation unless test exclusions are explicit and reported. A real run excludes two duplicated test sources, retaining 87 pairs; it provides preliminary learned/rule comparisons without inventing row-conversion or type ground truth. The interface, ingestion engines, review gates and earlier experiment formats retain their behavior. NLP and database workload/design optimization remain future tasks.

## V1.3: lexical text matching and combined evidence

Train-only word/character TF-IDF representations provide header, value and cross-header/value cosine features for a supervised pair classifier. A combined variant adds the four original rule features, and a header-only input ablation isolates a useful simpler baseline. Bounded JSON vocabulary/IDF/classifier export is checked against scikit-learn vectors, features and probabilities. The WDC evaluator supports all five frozen learners plus four controls, preserves prior artifacts/predictions and reports scoped allocation measurements in a separate replay. The first fixed comparison improves recall/F1 with additional false-positive and unknown proposals; semantic language models, application-model integration and database design/workload experiments remain separate future work.

The V1.3 validation follow-up fixes capped-vocabulary frequency ties with explicit raw-frequency/lexicographic selection. Existing model inference stays compatible; new fits report cutoff diagnostics and vocabulary hashes, with original experiments retained separately.
