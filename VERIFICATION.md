# Verification for Docify 1.12.2

Optimization now applies its measured winner, selects a compatible import destination and runs the destination review automatically. The user finishes with **Approve & import optimized batch**. Existing incompatible collections are preserved, and no destination document is written by optimization or comparison.

- Full suite with native MongoDB **7.0.48**, Linux/Python **3.12.16**: **819 passed, 18 optional skips**, two upstream warnings, **171.28 seconds**. Owned test databases were cleaned and the server stopped.
- Native automatic-selection acceptance measures indexed records, ticker grouping and date grouping under the same logical ticker read/summary workload. All operation results and complete facts are audited. The minimum measured eligible median is applied; groupings and workload fields persist separately in saved rules. Insert probes remain logically equivalent when a different storage grouping requires a new parent document, and all mutations are restored.
- The incompatible-destination regression preserves a pre-existing student document and unique index, automatically selects an optimized collection name, returns an updated 506-record preview and a completed validator/uniqueness review, then imports the approved batch. No actual destination collection exists before approval. A compatible known optimized collection can be reused; identical replay performs zero document writes.
- A failed automatic destination check leaves the optimized preview available but does not grant import authority. Optimized API imports require a valid comparison and explicit approvals; the legacy flat-import fallback cannot bypass these checks.
- Headless Chrome **158.0.8127.107** reproduced a ticker-only five/501 preview against an incompatible, validated `students_v02` collection. Automatic search recovered all 506 logical quotes, selected a measured design (five ticker-grouped storage documents in this run), selected a compatible destination, updated every preview/import control and enabled the final approval button without manual storage selection or comparison. Import, zero-write replay and saved-pipeline reuse passed. No JavaScript errors or mobile overflow occurred. The original student collection and indexes were unchanged.
- Rebuilt 1.12.2 wheel: **105 packaged source/fixture files**, all byte-identical to the source checkout. Extracted-wheel API, optimized controls and persisted workload policy passed with optional ML imports blocked. Wheel SHA-256: `be07cd1a7ca0e7bbcaebc7deafe1173e4edd4b94fa22dac051cec8d9a601a4d8`.
- All frontend JavaScript parses, changed guide links resolve, and Git whitespace checks pass. Frozen matching feature sources, the historical research planner and published research results are unchanged. Test stock data is fabricated; uploaded records are excluded from the branch.

The selected design has the lowest measured cost among eligible tested candidates for the declared workload, uploaded batch and current server. The approval button explicitly approves the displayed layout, effective destination and reviewed database changes; unavailable/blocking/stale checks retain their existing guards. See [UPGRADE-v1.12.md](UPGRADE-v1.12.md).

# Historical verification for Docify 1.12.1

This patch fixes layout measurement after an unsuitable record key has rejected valid source rows. It reconstructs the reviewed conversion from the original uploads, proposes a bounded date/identifier combination, rebuilds the complete preview, and only then times eligible layouts. Direct measurement cannot silently omit duplicate-key conflicts. Published stock fixtures contain fabricated data; uploaded records remain excluded.

- Full native MongoDB **7.0.48** suite on Linux/Python **3.12.16**: **816 passed, 18 optional skips**, two upstream warnings, **160.73 seconds**. Owned test databases were cleaned and the server stopped.
- The ticker-only regression initially accepts five and rejects 501. Identity recovery chooses `ticker + date`, restores **506 logical quotes with zero key rejections**, and measures both eligible layouts on the rebuilt input. Native tests verify complete import, zero-write replay, preserved conversion errors, no invented identity for contradictory quotes, no-key discovery, and protection of an existing ticker-only destination.
- Headless browser recovery reproduces that five/501 preview, displays the warning, recovers all 501 rows, updates the schema/key controls, measures layouts, imports all 506 logical quotes, replays without writes, and saves/reapplies the corrected pipeline. The final recovery run selected five grouped storage documents. Browser JavaScript and mobile-overflow checks pass. Earlier rule, enhanced-model and normal composite-key flows also passed. These observations are scoped acceptance evidence, not a universal performance claim.
- Final wheel contains **105 application/fixture files**, all byte-identical to source. Extracted-wheel base API and full-row identity recovery passed with optional ML imports blocked. Final wheel SHA-256: `27f1a68a0b928c1949d0392318a8a5110b5ee21c818b7084566cf90a356d7dbb`.
- JavaScript syntax and Git whitespace checks pass. The frozen matching feature files, historical shared research planner and published benchmark results remain unchanged.

After upgrading, restart the server and refresh the browser. Upload/revalidate the original files and rerun Measure; the old five-record report does not establish a layout for all 506 quotes. Review the proposed identity, and use a new destination if an incompatible ticker-only batch was already imported. See [UPGRADE-v1.12.md](UPGRADE-v1.12.md).

# Historical verification for Docify 1.12.0

V1.12 adds composite identities, actual application layout measurements, saved flat workflows, shared MongoDB clients and stage timings. The new measured selector is separate from the historical physical planner. Frozen feature implementations, model artifacts and published benchmark results are unchanged. Published regression fixtures contain fabricated stock symbols, dates and prices; uploaded data is excluded. These checks establish application behavior; they do not add a new holdout or performance campaign.

## Completed application checks

- Final full suite with a fresh isolated MongoDB **7.0.48** server, Linux/Python **3.12.16**: **808 passed, 18 skipped**, two upstream deprecation warnings, **159.25 seconds**. Optional integrations not enabled in this environment account for the skips. All owned test databases were removed and the server stopped.
- After replacing uploaded records with fabricated public regression fixtures, all **16 measured-layout/key tests passed again** against native MongoDB (18.35 seconds). The same browser stock flow was rechecked.
- Native stock acceptance covers five stock-shaped CSV files: **506 logical quotes**. Both flat (506 storage documents) and grouped (five ticker documents) imports pass. Identical replay attempts zero document writes; a partial upload changing one quote produces exactly one update and preserves all 506 quotes.
- Native checks also cover compound unique-index conflicts against existing records, concurrent-change blocking, equivalent reads/counts, restored timed updates/insertions, growth exclusions, database-import scoring, layout compatibility, owned cleanup after failure, and preservation of a temporary collection whose UUID changed.
- Composite-key unit checks cover typed components, separator ambiguity, timezone normalization, stable identities across file ordering, retained merge conflicts and immutable grouping fields. Flat pipelines retain the composite key and selected layout; legacy single-key schema/plan serialization stays compatible.
- Real headless Chrome **158.0.8127.107** tests passed for ordinary rule workflows, frozen-model proposals, explicit import/replay, and the stock workflow. The generated-fixture recheck selected 506 indexed documents for its measured read/update mix, retained all 506 logical quotes, replayed with no writes, and reapplied the saved pipeline; the native tests separately verify the five-document grouped representation. No JavaScript errors or mobile page overflow occurred. This observation does not establish the best layout for other workloads or servers.
- All **104 packaged application/fixture files**, including **29 frontend assets**, in the rebuilt 1.12.0 wheel match source bytes. An extracted-wheel smoke test passed outside the checkout with optional ML imports blocked: API/version, the measured-layout asset and composite conversion work without those optional libraries. Wheel SHA-256: `e95cb73920fc78a18ba7c66217c9f768302620380e71124e43ec30b1a5472dd7`.
- Changed Markdown relative links resolve, Python modules parse, frontend JavaScript syntax checks pass, and Git whitespace checks pass.

The selector reports the lowest measured eligible candidate cost for the uploaded batch, server and declared workload. It updates the preview; normal destination checks and explicit approval still precede guarded writes. Existing incompatible collections are not migrated automatically. See [UPGRADE-v1.12.md](UPGRADE-v1.12.md) for operation definitions, budgets, timing scope and acceptance commands.

# Historical verification for Docify 1.11.0

V1.11 brings the reviewed-import improvements into the browser application. The existing model feature implementations, frozen artifacts, historical school-layout planner and published benchmark result JSON remain unchanged. This is application acceptance evidence, not a new matching-quality or performance campaign.

## Completed application checks

- Full suite with a fresh isolated MongoDB **7.0.48** server on Linux/Python **3.12.16**: **792 passed, 18 skipped**, two upstream deprecation warnings, 134.58 seconds. The skips are optional external/encoder/research integrations; no new holdout evaluation was run. All owned test databases were removed and the server was stopped.
- Native application tests completed **1,105- and 25,000-record** upload/review/compare/import flows, one overall durable history entry and unchanged zero-write replay. A duplicate split across distant write chunks blocks the whole incoming batch. Other tests cover mandatory pre-write conflict checks, retained acknowledged counts after an uncertain later command and no application retry of that command.
- Real browser acceptance with **Chrome 158.0.8127.107** passed both the default rule workflow and the configured frozen-model workflow: upload, explicit mapping review, preview, layout-cost advice and 390-pixel mobile layout. Enhanced proposals start unconfirmed. The enhanced run also completed a native MongoDB import and zero-write replay in an owned disposable namespace. Both browser runs had **zero JavaScript errors, zero failed API requests and no horizontal page overflow**; browser/server/database resources were cleaned up afterward.
- Product contract tests cover disabled normal demo routes, runtime versions, read-only MongoDB reachability and error privacy, model/reference identities, explicit confirmation of mappings and skipped fields, candidate budgets, incomplete layout evidence, growth exclusions, ties and finite numeric input validation. Invalid NaN/Infinity advisor requests return 422 instead of failing during error rendering.
- All **100 packaged application/fixture files** in the rebuilt 1.11.0 wheel match source bytes. The extracted-wheel API and enhanced frozen-model inference also pass outside the checkout with imports of scikit-learn, NumPy, pandas, ONNX Runtime, tokenizers, Valentine and PuLP explicitly blocked. Wheel SHA-256: `0f6d63a7d220b8ed37747c876c650e5256c04b4284bea50a1d70834b0b196b9e`.
- JavaScript syntax, Git whitespace and current documentation-link checks pass.

The application still requires explicit write approval and repeats comparison, validator and uniqueness checks before writing. The 25,000-record review allowance is subject to the existing byte/time budgets; it does not promise arbitrary document sizes or resumable ingestion. The optional layout advisor uses supplied costs and constraints, reports uncertainty and never changes MongoDB. See [UPGRADE-v1.11.md](UPGRADE-v1.11.md) for configuration and reproducible acceptance commands.

# Historical verification for Docify 1.10.0

V1.10 builds on V1.9 commit `660f89315e72aa4e917f5e640abcfe0029d3c901`. It adds a separate four-scenario matching experiment, nested JSON import fixtures, detailed MongoDB phase timings and opt-in batching of unchanged uniqueness predicates. Existing models and the nine legacy matching/training/encoder implementations are unchanged. The browser's suggestion and row-wise checking defaults are preserved.

## Completed checks

- Pre-merge validation of the combined V1.7–V1.10 application and tests: **766 passed, 13 skipped**, 16 upstream warnings, 118.32 seconds. This run used native Valentine, the prepared encoder and a fresh isolated MongoDB 7.0.48 process. All generated namespaces were removed and the server was shut down. Publication changes are documentation and aggregate results only; the 96 application files remain identical to the evaluated V1.10 implementation.
- Final documentation/package checks: 32 relative links resolve, all 10 complete Bash blocks in the changed Markdown files pass `bash -n`, every frontend JavaScript file passes `node --check`, compact result fields match the supplied holdout summaries exactly, and Git whitespace checks pass. A rebuilt 1.10.0 wheel contains all 96 application files byte-identical to source; its SHA-256 is `0ce629129c4e63abecd095a0d535dbfa7df0d67289832373e4f86eacc5595539`.
- Full suite with native Valentine, the prepared MiniLM encoder, and a fresh dedicated MongoDB 7.0.48 server: **766 passed, 13 skipped**, 16 upstream warnings, 128.97 seconds. The remaining skips are unrelated opt-in workload integrations. No generated benchmark/test namespaces remained after the suite.
- The 1.10.0 wheel includes all **96 application files**, byte-identical to source, and prepared the final benchmark inputs outside the source checkout. Wheel SHA-256: `b57e677622e8caf48ff2281a7f7f45e44cb4d20d71309a1a1af148fa2f21730a`.
- Seven complete Bash blocks in `UPGRADE-v1.10.md` passed shell syntax checks.
- Native and contract checks cover sparse/missing/null keys, own-document updates, conflicting existing array elements, incoming duplicates, incomplete batched results, conflict races before writing, preserved full nested values and unchanged replay. A live before/after nested-import test verifies identical mapping/outcome audits and rejects an altered repetition inventory.
- Relatedness labels are opened only after scoring. Both matchers' complete shared-view hashes are checked across methods and repetitions. Model/input/resource/code identities are sealed, and an evaluation protocol mismatch is rejected before a release marker is created.

## Four-scenario development evidence

This completed Linux/Python 3.12 run used 48 synthetic development pairs, three domain families, flat/nested representations, clean/noisy target headers, 100 rows per table, the same first 20 sampled rows per method, and three cold trials each. Join fixtures interleave common and unique entities so the sampled prefix preserves the intended overlap. At this implementation-validation stage the 48 reserved family-transfer cases had not been scored. The subsequent completed Mac holdout is recorded below and in [BENCHMARK_RESULTS.md](docs/BENCHMARK_RESULTS.md).

| Scenario | COMA-with-values F1 | Original TF-IDF F1 | Measurement TF-IDF F1 |
| --- | ---: | ---: | ---: |
| Unionable | 1.0000 | 0.8571 | 0.8780 |
| View-unionable | 0.9231 | 0.9231 | 0.9231 |
| Joinable | 0.4615 | 0.6667 | 0.8000 |
| Semantically-joinable | 0.4615 | 0.6667 | 0.8000 |

Every method retrieved every true column correspondence at its frozen operating point. In each joinable category, COMA had 12 true and 28 false proposals, original TF-IDF 12 true and 12 false proposals, and measurement TF-IDF 12 true and 6 false proposals. All three had recall@ground-truth of 1.0 on both joining categories: the F1 difference is fewer extra proposals, not a demonstrated ranking or semantic row-resolution advantage. COMA remains stronger on unionable fixtures. Scores are descriptive synthetic development observations, not independent real-data superiority or significance evidence.

The benchmark does not execute semantic row joins, discover arbitrary nested schemas, or infer automatic consolidation policies. Arrays remain named atomic JSON cells for matching. The separate actual-import extension tests explicit supplied schemas, reviewed mappings and preserved nested values. See `UPGRADE-v1.10.md` for complete reproduction, phase definitions, before/after controls and one-use holdout commands.

## Completed shared-import optimization and nested checks

On the same Linux/Python 3.12 validation host, the original 15 synthetic development cases at **1,000 rows** were repeated three times for each of COMA, original TF-IDF and measurement TF-IDF, in both row-wise and batched modes. The source code, corpus, models, sampling, backend and other pipeline settings matched; only unique-check grouping differed. Recorded host environments and MongoDB versions also matched. Both modes used the same dedicated MongoDB 7.0.48 server with a 0.25 GiB WiredTiger cache and fresh owned collections for each case. These timings are hosted validation evidence, not predictions of the user's Mac performance.

| Configuration | Original reviewed machine seconds | Batched reviewed machine seconds | Time reduction |
| --- | ---: | ---: | ---: |
| valentine-coma-values | 19.759674 | 8.222479 | 58.39% |
| tfidf | 19.081600 | 7.555672 | 60.40% |
| tfidf-measurements | 18.824576 | 7.510530 | 60.10% |

Values are medians of complete 15-case machine-processing totals, including parsing, matching, reviewed preview, comparison, destination checks, journaling and acknowledged writes; they exclude human review, benchmark seeding and truth auditing. All methods retained F1 1.0, zero corrections out of 105 decisions, correct automatic/reviewed final database states and zero-write replay across all repetitions. This is a shared Docify workflow optimization that also benefits COMA; it is not a model-specific database-performance advantage or a standalone import-product comparison. The raw three-trial distributions are retained; no significance claim is made.

For original TF-IDF, initial uniqueness validation fell from 7.802 to 2.010 seconds. Mandatory pre-write uniqueness rechecking fell from 7.742 to 1.958 seconds. Neither check was removed.

A separate batched nested-import run completed **30 development cases at 100/1,000 rows**, one trial per configuration. All three methods required zero corrections out of 240 field decisions, and all 30 automatic and reviewed database states were correct, including ordered nested object arrays, empty/null arrays, missing required arrays, invalid nested items, preserved existing fields and unchanged replay. A separate **single dirty nested case at 10,000 rows** passed for all three configurations; that check establishes chunking/correctness, not a completed repeated 10,000-row performance campaign.

The hosted implementation-validation protocols were frozen without releasing annotations. The later user-run Mac protocols were released for the completed final holdouts recorded below; they must not be reused as unseen evaluations. No generated namespace remained after the hosted validation runs.

## Completed final Mac holdouts — December 6, 2026

The final user-supplied relatedness and nested-import reports were checked against the frozen protocols supplied earlier. Both holdout plan hashes match their frozen plan definitions; methods, models, thresholds, row windows, repetitions, backend/mode settings and source-family inventories match. Every method has three complete trials with deterministic outcome hashes. All relatedness candidate confusion matrices were independently recomputed, and common-view hashes agree across methods/repetitions. The 810 nested database-arm audits and 810 no-write replay audits passed; owned collections were removed. This review does not independently authenticate hardware allocation or reconstruct missing external raw inputs.

On 48 relatedness holdout tasks, COMA / original TF-IDF / measurement TF-IDF achieved F1 **86.44% / 85.00% / 88.31%**. The measurement model has **1.87 percentage points higher F1**, **15.63% fewer false proposals**, **56.77% less matching time** and **83.61% less Python worker peak RSS** than COMA. All methods retain every true pair. COMA wins unionable F1; both join categories improve from 48.00% to 80.00% with the measurement model. Join ranking is already correct for COMA.

On 45 nested import holdout tasks at 100/1,000/10,000 rows, all methods have zero corrections out of 360 decisions and all automatic/reviewed MongoDB states correct. Complete reviewed machine medians are **130.778 / 129.715 / 130.816 seconds**, respectively, with overlapping ranges. These results do not establish a material complete-import speed advantage. The controlled Mac development uniqueness comparison at 1,000 rows gives reductions **75.48% / 73.83% / 73.77%**, a shared workflow improvement benefiting all matchers.

See [the final benchmark report](docs/BENCHMARK_RESULTS.md) and [compact measured distributions](docs/benchmark-results-v1.10.json) for source checksums, raw ranges, detailed scope and scenario results. These are synthetic family-transfer evaluations; the original WDC and earlier hosted validation remain separate evidence. The evaluated application and frozen model source files were not changed while publishing these documentation updates.

## User-supplied V1.9 Mac scaling evidence

The completed original import scaling run provided in this conversation used an Apple M3, 16 GiB host RAM, Python 3.14.4 and MongoDB 7.0.48. It contained 45 synthetic development tasks at 100/1,000/10,000 rows, three cold trials per configuration. Source summary SHA-256: `2fd1083864c1f0c52f54991a6556c72a8362e7f19e04052ef7f2643ea48f7c68`.

All three configurations had F1 1.0, zero mapping corrections out of 315 decisions, and correct automatic/reviewed database states with no-write replay. COMA's median match-plus-selection time was 0.504049 seconds and worker peak 558.83 MiB; original TF-IDF 0.205310 seconds and 321.22 MiB (59.27% less matching time, 42.52% less memory); measurement TF-IDF 0.225585 seconds and 325.27 MiB (55.25% less matching time, 41.80% less memory). These are whole-45-case matching totals. The corresponding complete reviewed machine times were 302.039, 302.872 and 301.764 seconds: matching-stage reductions were not complete import-time reductions. These Mac measurements are separate from hosted Linux validation below.

# Historical verification for Docify 1.9.0

V1.9 compares matcher substitutions through the same reviewed application functions and provides an opt-in reference-aware proposal CLI. The existing browser default, prior model artifacts and nine legacy feature/training/encoder implementations retain their behavior. The new fixed profile refinement was designed after development-only diagnostics; it was not selected on an unseen evaluation.

## Checks completed

- Full suite after restoring the exact published sources: **726 passed, 22 skipped**, 16 upstream warnings, 100.58 seconds. The skips are opt-in integrations.
- All **40 new checks passed** with prepared native Valentine resources and a dedicated live MongoDB server, including the real importer, local journal, guarded updates, preserved fields and no-write replay.
- MongoDB **7.0.48**, downloaded from the official distribution endpoint and checked against its published SHA-256: `0412c4e1fad0ae2bb6503ba79c5bdcbd71b09c8a71e04f9173f28d40d101916b`. The isolated validation server used a 0.25 GiB WiredTiger cache. This is a Linux validation environment, not the user's Mac or the Docker resource limits.
- The 1.9.0 wheel contains all **92 application files**, byte-identical to source. It also creates an unapproved application review plan successfully outside the checkout.
- A compatibility run loaded the original frozen TF–IDF and V1.8 combined measurement model without retraining. Both completed all 15 synthetic development cases without mapping corrections; their old WDC scores are unchanged by this new task.
- A separate live check completed dirty student imports at **1,000 and 10,000 rows** for all four rule/refinement configurations. It verified exact final business facts after oracle-assisted review, preserved existing fields, recorded import history and replayed with no additional writes. These two tasks are a correctness check, not the full three-size performance matrix.
- Repeated development measurements below use new completed runs. Earlier interrupted extended runs are excluded. The project evaluation split remains unused.

## Direct learned-model comparison through actual imports

All 15 development tasks at 100 source rows, three domain families and **three cold trials per configuration**. All unassisted model mappings were correct and both automatic and reviewed MongoDB business-state checks passed for every case. The three repetitions measure cost; accuracy denominators are not tripled.

| Configuration | F1 | Corrections | Matching + selection seconds | Python worker peak MiB | Time reduction vs COMA |
| --- | ---: | ---: | ---: | ---: | ---: |
| valentine-coma-values | 100.00% | 0/105 | 0.191458 | 260.31 | 0.00% |
| tfidf | 100.00% | 0/105 | 0.069308 | 44.75 | 63.80% |
| tfidf-measurements | 100.00% | 0/105 | 0.078161 | 45.77 | 59.18% |

## Existing rule matcher and shared-refinement ablation

Thirty tasks at **100 and 1,000 rows**, three source families, three cold trials per configuration. The refinement is applied to both Docify's rule scorer and COMA as a control. Unassisted errors remain in the reports; all oracle-reviewed imports passed full business-state checks and no-write replay.

| Configuration | F1 | Corrections | Matching + selection seconds | Python worker peak MiB | Time reduction vs COMA |
| --- | ---: | ---: | ---: | ---: | ---: |
| docify-hybrid | 63.31% | 92/210 | 0.135599 | 58.48 | 63.25% |
| docify-profile | 99.44% | 2/210 | 0.185745 | 58.82 | 49.65% |
| valentine-coma-values | 100.00% | 0/210 | 0.368930 | 273.92 | 0.00% |
| valentine-coma-values-profile | 100.00% | 0/210 | 0.398043 | 274.15 | -7.89% |

The profile refinement reduced mapping corrections from 92 to 2 (**97.83% fewer**) compared with the old hybrid. This is an improvement to the untrained application rule path, not a gain over the frozen TF–IDF model, which already required no corrections on the smaller learned-model comparison. COMA remains a strong baseline.

## Interpretation and next evaluation

These are completely labeled **synthetic development tasks**, constructed from six-column business templates and deliberately different header/value conditions. They are separate from the partially labeled WDC experiment and the previously inspected WDC regression split. They do not establish independent real-world superiority or reproduce the published Valentine benchmark.

Matching-plus-selection times are summed across the selected cases and summarized across cold trials; they exclude imports/model setup and are not MongoDB query times. Complete reviewed machine-processing times, setup-inclusive worker wall times, per-size results and raw trial values are retained in each summary. Human review and truth auditing are excluded from machine-processing time; corrections are simulated mapping edits, not measured user time saved. Python worker RSS includes the full workflow and excludes MongoDB server memory. Shared validation and writes can dominate end-to-end time, so a matching-stage saving must not be described as the same percentage reduction in total import time.

Use `UPGRADE-v1.9.md` for the exact Mac pilot, scaling and learned-model commands. Freeze the selected implementation and configuration before evaluating the reserved source families, and collect independently reviewed real tasks before making broader claims. No evaluation scores were used to tune this implementation.

# Historical verification for Docify 1.8.0

V1.8 is stacked on published V1.7 commit `b180fdb80ac3b43b9637b85cd135878df4965b17` (draft PR #15). It adds separate measurement models and extends the benchmark model dispatcher without changing any of the nine legacy feature/training/encoder source files. Frozen model artifacts and the production MongoDB workflow are unchanged. Generated models, corpora, vocabularies and reports remain outside source publication.

## Checks completed for V1.8

| Check | Result |
| --- | --- |
| Full suite with real encoder and external resources | **687 passed, 21 skipped**, 105.77 seconds; MongoDB opt-ins remain disabled |
| New measurement tests | 31 passed with native external integration enabled |
| Feature behavior | Unit aliases, powers, unknown/ambiguous/damaged/compound units, quantities, qualifiers and non-veto behavior covered |
| Training integrity | Fixed design written before label parsing; only explicit train labels passed to four fits; development used for the declared threshold grid; test labels not parsed |
| Artifact checks | Corrupt checksums, embedded base, feature order, dimensions, finite weights and provenance rejected; deterministic model identities verified |
| Input protocol | Shared sample-row mismatch, uncapped inputs and unsupported legacy evaluation rejected |
| Compatibility | All five existing model families load; all 515 frozen TF–IDF development candidate rows byte-equivalent as parsed JSON to V1.7 |
| Real training experiment | 71 train pairs, 1,055 labels (177 positive, 878 negative); 18 development pairs, 322 labels; four fixed ablations |
| Repeated development comparison | Six configurations; five cold workers and five warm measured passes per method; complete reports and repeat checks passed |
| Saved-error analysis | New combined model audited against both frozen TF–IDF and the matched retraining control |
| Wheel | Version 1.8.0; all 86 application files match source bytes |
| Portable inference | All four extracted-wheel models scored 515 development candidates outside the checkout with imports of scikit-learn, NumPy, ONNX Runtime, pandas, PuLP, Valentine and PyMongo forbidden |
| Guide | All six complete Bash blocks passed syntax checks |

The initial experiment fits the same frozen TF–IDF vocabulary/IDF with a matched lexical control and three feature ablations. Classifier weights use training labels only. Each ablation uses the declared development F1/precision/threshold selection grid. Feature definitions and fitting settings were not changed after observing these development outcomes.

| Configuration | Selected threshold | Development TP | FP | FN | F1 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Original frozen TF–IDF | 0.75 | 44 | 16 | 15 | 0.7395 |
| Matched lexical control | 0.85 | 41 | 11 | 18 | 0.7387 |
| Unit features | 0.80 | 44 | 15 | 15 | 0.7458 |
| Quantity/qualifier features | 0.80 | 43 | 13 | 16 | 0.7478 |
| Combined features | 0.80 | 43 | 13 | 16 | 0.7478 |
| COMA with values | Native selection | 45 | 11 | 14 | 0.7826 |

At these development-selected operating points, the combined model fixes four of the original model's false positives, introduces one new false positive and loses one correct match. Against the retraining control it recovers two correct matches while making two more false positives overall. The ablations therefore do not establish a uniform improvement in precision and recall, and COMA still has higher development F1. The observed F1 change versus the frozen original is approximately +0.83 percentage points, not an independent or statistically established gain.

Training coverage is a material limit: among the 1,055 explicit training labels, **zero pairs have two recognized explicit units** under the conservative parser. Consequently `unit_both_known`, `unit_equal`, `unit_scale_difference` and `unit_dimension_difference` all retain zero fitted coefficients. Unit-one-known has support in 45 training pairs and unit ambiguity in 25. Quantity conflict has support in 18 pairs; qualifier conflict in seven. This is evidence that additional independently labeled training coverage is needed for direct unit-conflict learning. No development examples were copied into training and no manual unit veto or exception mapping was added.

Validation is Linux/Python 3.12, not the user's Mac. Repeated scoring and memory outputs verify execution but are not controlled performance claims: the full tests ran concurrently on the shared host. Baselines and the new models use the same first-20-row/cell-clipping protocol for comparison. The development set informed this feature design and threshold selection; the previously inspected WDC test set was not evaluated for this change. An independent evaluation and external database-design comparison remain future work. The existing 16 upstream deprecation warnings remain.

---

# Historical verification for Docify 1.7.0

V1.7 is based on `main` after the V1.5, V1.6 and V1.6.1 pull requests were merged. Parent commit: `f3532a93358337607b74ccec186b047a637a4531`; base tree: `9009bd2b9d10517626d271315743740e55c83a48`. Publication overlays the changed UTF-8 source and documentation files onto that remote tree, preserving unrelated legacy entries absent from the local checkout. Datasets, frozen models, encoders, prepared language archives and generated reports are excluded from source publication.

## Development error-analysis addition — December 5, 2026

The `analyze-external` command analyzes a completed development comparison without rescoring, fitting, threshold search, encoder access or database operations. It audits all stored configurations, then exports a chosen pair's missed matches, false positives, shared errors, unresolved disagreements and per-table counts. Native absent scores remain null; genuinely returned zero scores remain native proposals. The command verifies the sealed plan, completed-summary checksum, candidate matrices, labels, decisions, metrics and denominators and rejects regression before reading its prediction rows.

| Analysis check | Result |
| --- | --- |
| Full suite with real encoder and prepared external resources | **656 passed, 21 skipped**, 102.80 seconds; MongoDB opt-ins remain disabled |
| New analyzer tests | 34 passed; 80 external matching/solver/analysis tests in total |
| Integrity checks | Duplicate/missing/ambiguous candidates, mismatched labels/headers, null/zero-score policies, wrong decisions, counts, ratios, methods, checksums, failed state and changing input files covered |
| Read-only behavior | Source bytes retained; network and scorer calls forbidden during successful analysis; existing output is never overwritten |
| Split guard | Regression rejected before opening its candidate predictions |
| Real saved development pilot | All nine configurations audited; 18 table pairs, 322 labels, 4,635 rows |
| Paired known errors | Four true matches only COMA finds, three only TF–IDF finds; 14 false positives only TF–IDF makes, nine only COMA makes; 13 shared errors |
| Unresolved evidence | 193 unknown pairs; 11 differing proposals exported without declaring either method correct |
| Portable wheel | All 83 application files match source; real saved-run analysis completed outside the checkout with imports of Valentine, ONNX Runtime, scikit-learn, NLTK, pandas, PuLP, NumPy, psutil and PyMongo explicitly forbidden |
| Documentation/compatibility | Seven complete Bash blocks passed syntax checks; all ten frozen model/training/encoder sources unchanged |

The diagnostic run uses the saved Linux development pilot from the CBC correction, whose aggregate scores match the supplied Mac development HTML report. The Mac candidate-level files were not supplied, so individual Mac error identities have not been independently checked; the new command lets the user audit that exact run locally without repeating matching. Pilot TF–IDF has TP/FP/FN = 44/16/15; COMA with values has 45/11/14. The observed TF–IDF-minus-COMA F1 difference is −4.31 percentage points. The exploratory paired table-pair bootstrap (2,000 resamples, seed 42, 18 clusters) gives a percentile 95% interval of approximately −9.69 to +1.94 points. This is development evidence with unverified cluster independence, not statistical significance, an independent holdout, a measured model improvement or a Mac runtime result.

Models and thresholds are unchanged. This command produces diagnostic evidence; it does not fit corrections from the inspected regression set, create exception mappings or claim a new holdout has been acquired. The same 16 upstream deprecation warnings described below remain in the full run. Earlier verification counts are retained as historical records of their respective changes.

## CBC compatibility correction — December 5, 2026

The Mac traceback identifies PuLP's bundled `osx/i64/cbc` executable failing with `OSError: [Errno 86] Bad CPU type in executable` during Valentine's correlation clustering. Small matching fixtures did not guarantee that this optimization branch was exercised. The correction adds a real integer optimization preflight, an explicit `--cbc` path, bundled-to-PATH fallback after a failed probe, and a scoped redirect to `PuLP.COIN_CMD`. It preserves Valentine's optimization model and arguments and restores the original factory afterward, including on exceptions. No installed package files are edited.

The selected CBC path, version and binary SHA-256 are frozen in the plan and summary and checked in workers. Preflight failure creates no benchmark output directory and starts no matching workers. An invalid explicit path fails rather than silently choosing another executable. The corrected source extends published V1.7 commit `9a0554b64302e55604d868b6638544146a473624`.

| Correction check | Result |
| --- | --- |
| Full suite with real encoder and prepared external resources | **622 passed, 21 skipped**, 131.98 seconds; MongoDB opt-ins remain disabled |
| Additional tests | 12 solver tests; 46 external matching/solver tests in total |
| Architecture failure | Simulated errno 86 verifies native-PATH fallback and explicit-path failure behavior |
| Actual CBC invocation | Integer optimum 2 verified; actual Valentine clustering solved with the chosen binary and original `RandomS 42` argument |
| Guard behavior | Invalid/incomplete/fractional probe results, executable mutation and preflight-before-workers covered; factory restored on success and failure |
| Real WDC development pilot with explicit CBC path | All nine configurations completed on 18 table pairs and 322 explicit labels |
| Matching compatibility | All 4,635 retained candidate rows identical to the original Linux pilot |
| Wheel | All 82 application modules/assets match source; extracted-wheel DistributionBased WDC pilot completed outside the checkout |
| Documentation/compatibility | Six complete Bash blocks passed syntax checks; all ten frozen model/training/encoder sources retain their bytes |

Native validation uses the existing Linux/Python 3.12 workspace with PuLP 3.3.2 and CBC 2.10.3, executable SHA-256 `2e17077752aa52b06385ad248c9e90bb4f1ce34038c34c94e1012ca6adea5cc7`. It verifies the adapter and real optimization branch; it does not claim an observed Apple Silicon/Homebrew run. The guide provides a native Mac CBC pilot for that remaining check. Upstream PuLP 4.0 migration deprecations and the existing AnyIO/pytest deprecation produce 16 warnings in this run; there are no test failures.

Matching wall time includes the CBC child process. The existing Python-worker CPU and RSS fields exclude that child's CPU and memory. Different CBC builds can affect ties and resource use; their identities must remain attached to reported results. Prior failed run directories are preserved, and this correction does not claim automatic resume or combine their measurements with new runs. Prepared NLTK resources and frozen model files remain reusable.

## Initial V1.7 checks

| Check | Result |
| --- | --- |
| Full suite with real encoder and prepared external resources | **610 passed, 21 skipped** in 93.83 seconds; the existing MongoDB integration checks were not enabled for this matching milestone |
| New external tests | 34 tests included in that full run; 29 pass and five native tests skip when external resources are not opted in |
| Native external fixture execution | All four pinned Valentine configurations scored with socket connections forbidden; the complete suite exercised two cold workers and two measured passes in one warm worker per method |
| Frozen-model compatibility | Existing gradient boosting, TF–IDF, TF–IDF + rules, semantic and semantic + rules artifacts loaded without retraining |
| Real WDC development pilot | Nine configurations; 18 table pairs, 36 tables, 713 sampled rows, 322 explicit labels (59 positive, 263 negative) |
| Retained candidate evidence | 515 positional candidates per method; 4,635 rows across the nine configurations; absent native proposals retain null scores |
| Resource preparation | Four pinned NLTK archives; 228 verified extracted files; bundle identity `13cb2bd270107e0d083b4ca8689f2d30aed18dbb5c07e22fd053bf805d548fbe` |
| Wheel | Version 1.7.0; all 81 application modules/assets match source bytes |
| Extracted-wheel check | COMA schema-only completed the real 18-pair WDC development pilot from outside the source checkout |
| Compatibility source check | All ten frozen matching/training/encoder source files retain their V1.6.1 bytes |
| Guide commands | All five complete Bash blocks passed syntax checks |
| Git whitespace | Passed |

The full run enables `DOCIFY_TEST_EXTERNAL_RESOURCES` and `DOCIFY_TEST_ENCODER`, and sets `ORT_DISABLE_TELEMETRY=1`. One upstream AnyIO/pytest deprecation warning remains. The new tests cover sparse/zero-score proposals, explicit versus unknown labels, many-to-one matches, shared row windows, ambiguous headers, overlap declarations, invalid protocols, repeated evidence drift, checksum/path handling, offline native execution and report escaping.

The nine-configuration pilot uses one cold measured pass, no warmup and the shared first-20-row window. It validates execution and evidence on a shared Linux/Python 3.12 workspace; it is not the recommended repeated Mac performance study. COMA with values obtained development F1 about 0.783 and Docify TF–IDF about 0.739 under this input protocol. These observations do not establish a universal winner, independent generalization, or a controlled speed advantage. All methods must be rerun together for final timing comparisons, and settings must not be tuned on the already inspected test split.

The implementation fingerprints inputs, code, native defaults, package versions, resources, thresholds and encoder identity. Native external returned-proposal selection and frozen Docify thresholds remain distinct declared policies. Unlisted labels are unknown; no global one-to-one filter or row-conversion ground truth is added. Scores and decisions must agree on repetitions within tolerance `1e-9`. Sampled RSS describes the whole worker rather than incremental model memory, and a warm worker contributes one independent worker-memory observation.

This milestone adds external **matching** comparisons only. It leaves the application suggestion workflow, MongoDB writes and shared database layout planner unchanged. Controlled schema noise, a prospectively reserved external holdout, DBSR/DocDesign integration and external database-design performance comparisons remain future work. The historical verification sections below record their original release context; their references to then-open PRs are not the current repository state.

---

# Historical verification for Docify 1.6.1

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
