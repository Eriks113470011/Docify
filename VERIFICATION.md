# Verification for Docify 1.1.0

Based on merged V1.0 main commit `a4bf87323b0acdb612aa32e18b9fc6712c45df25` in `Eriks113470011/Docify`. All 113 relevant local baseline files matched GitHub's merged tree by Git blob hash before implementation. Existing tracked Finder/state files were preserved.

| Check | Result |
| --- | --- |
| Full Python suite, including both optional learners | 359 passed |
| Opt-in live MongoDB tests | 8 skipped; no dedicated test URI supplied |
| New V1.1 Python tests | 43 passed |
| JavaScript syntax | All nine application scripts passed `node --check` |
| DOM-contract harness against running local APIs | Passed; no MongoDB deployment writes |
| Actual logistic and boosted-tree fits | Passed with scikit-learn 1.8.0 and seed 42 |
| Portable fitted/exported prediction parity | Maximum absolute error below 1e-9 for both learners on train/development vectors |
| Synthetic test oracle conversion | 9/9 labeled records matched |
| Synthetic test predicted field mappings | Logistic 8/12; boosted trees 10/12; four rule controls 3/12 through 9/12 |
| Synthetic test predicted-conversion correctness | Logistic 0/9; boosted trees 4/9, including blocked records in denominator |
| Existing local NASDAQ development pilot, offline | Both learners: 30/30 field mappings, 506/506 predicted and oracle conversion outcomes |
| Wheel metadata | Version 1.1.0; optional `models` extra present |
| Wheel source integrity | All 53 application modules/assets match tested source byte-for-byte |
| Extracted-wheel-only evaluation | Passed; scikit-learn/numpy/joblib/pickle imports blocked, invalid MongoDB URI unused |
| Git whitespace check | Passed |

## Experiment acceptance

Tests exercise actual fits of both learners, balanced candidate classes, train-only fitting and development-only threshold selection. Changing test labels without changing train/development inputs leaves fitted parameters and policy identical; test labels are not parsed during training. Training rejects missing train/development splits, fewer than two training source groups, missing explicit skips, absent positive pairs and incomplete labels. Existing manifest protections continue to reject source-family/identical-byte split overlap, changed hashes, path escapes and invalid JSON.

Cross-manifest frozen evaluation rejects training groups or bytes. Final-test evaluation additionally rejects threshold-selection development groups or bytes, including renamed groups hiding identical source bytes. Allowed development reuse is marked as selection data. Separate tests check review-only fallback, explicit null metrics, wrong high-confidence suggestions, precision/recall/F1, recall at three, ties, warnings, collisions, unconfirmed outputs and feature-cache isolation between different models.

Oracle conversion and predicted-mapping conversion are reported separately. Synthetic books/weather labels were handwritten independently of predictions. Cases contain unfamiliar field names, irrelevant numeric fields, ambiguous candidates, mixed types, invalid dates, required values, range constraints and duplicates. Colliding predictions block diagnostic conversion and retain all records in the complete denominator. Deliberately wrong oracle labels produce CLI exit 1 with reports, while invalid arguments produce exit 2 without publishing. Prior outputs are not overwritten, and input changes during training prevent publication.

Strict JSON models reject malformed/missing/boolean versions, unknown fields, altered checksums/features, overlapping train/development provenance, incorrect coefficient shapes, nonfinite numbers, duplicate JSON properties, non-JSON input and oversized files. Tree checks reject cycles, shared/unreachable nodes, invalid indices/features and excessive depth. A boundary test checks float32 tree comparison behavior; extreme sigmoid scores remain finite. Fitted/exported parity is also checked on every training run.

## Pilot and database evidence

The existing external NASDAQ pilot was evaluated offline with both frozen synthetic-trained models. Its five files have identical six-column schemas and belong to one development source family. All 30 mappings and 506 oracle/predicted conversion outcomes matched the supplied labels. No source data, pilot manifest, model weights or run outputs are committed. These results establish adapter compatibility on a previously inspected development baseline, not unseen-schema generalization.

The user separately reported successful Atlas pilot imports: first 506 inserted with zero rejections; repeat 506 unchanged with zero new inserts/modifications; Compass still showed 506 documents and expected date/numeric types. That is user-reported pilot evidence, not a native integration-suite run performed here. All eight opt-in live MongoDB tests remain skipped. No user Atlas database was written during V1.1 implementation.

## Application and packaging

The full existing suite passes alongside the new tests. The DOM harness retains search/pages after 100, filtered downloads, full-batch import scope, stale-response guards, schema/unique gates, pipeline restore/transfer and safe text rendering. Only interface version labels changed. A rendered-browser visual walkthrough was not performed.

All 53 wheel application files match tested source bytes. A separate process imports only the extracted wheel outside the source tree and runs frozen boosted-tree test evaluation while blocking training/serialization dependencies. It matches the 9/9 oracle records and 10/12 field predictions. Corpus fixtures and upgrade/research guides are repository files, not packaged datasets.

## Limits

The learners are offline field-mapping experiments. The interface, deterministic default matcher, database adapters, write gates and persisted-state formats retain their existing behavior. No NLP, learned type inference, multi-file assembly evaluation, database schema/index optimization or representative workload benchmark was implemented.

The synthetic sample is small and intentionally difficult; its poor predicted-conversion scores must remain visible. It is not a final research test set or evidence that a trained model should replace the production baseline. Source-family independence and label correctness still need curator review. Hashes do not authenticate provenance, prove independence or detect semantic derivatives assigned misleading groups. Development-selected thresholds and uncalibrated scores do not guarantee precision on new data.

Model commands are bounded synchronous, in-memory operations with no worker timeout. RSS is lifetime process memory, including imports and all cases; prediction timings exclude parsing/profiling/conversion and include a feature-score cache. These measurements are not per-method incremental memory or database throughput. Final filesystem errors can leave a partial newly created run directory. Dependency versions, seeds and exact inputs matter for reproduction.

Two upstream deprecation warnings remain: AnyIO/pytest CallSpec2 and Starlette/HTTPX. See `UPGRADE-v1.1.md` for commands, artifact details and research preparation.
