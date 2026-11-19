# Verification for Docify 1.3.0

Based on merged V1.2 main commit `1ab1af80e517d06332887b4c8d875967f98cca09` in `Eriks113470011/Docify`, tree `caec318edbb3a79a4a72fbde007d82e39c7f0570`. All 135 locally tracked baseline files matched GitHub by Git blob hash before changes. Additional legacy remote entries are preserved by the base-tree overlay. V1.3 is published separately for review.

| Check | Result |
| --- | --- |
| Full Python suite with optional learners installed | 440 passed |
| New lexical NLP tests, including cutoff reproducibility | 43 passed |
| Opt-in live MongoDB tests | 8 skipped; no dedicated test URI supplied |
| JavaScript syntax | Nine scripts passed |
| Local API/DOM-contract harness | Passed; no MongoDB deployment writes |
| Real TF-IDF, combined and header-only fits | Passed on the pinned WDC train/development splits |
| Fitted/exported vector parity | Maximum absolute error about 2.22e-16 |
| Fitted/exported pair-feature parity | Maximum absolute error about 1.22e-15 |
| Fitted/exported probability parity | Maximum absolute error about 8.88e-16 |
| Frozen V1.2 model compatibility | Both original JSON definitions load unchanged |
| Prior six methods' detailed test predictions | Byte-identical to saved V1.2 JSONL output |
| Wheel metadata | Version 1.3.0 and existing optional models extra |
| Wheel source integrity | All 57 application modules/assets match tested source bytes |
| Extracted-wheel ordinary inference | Nine-method development evaluation with sklearn/numpy/joblib/pickle imports blocked |
| Extracted-wheel optional allocation replay | Passed with ML imports and pickle deserialization blocked |
| Git whitespace check | Passed |

## Text representation and safe export

The two full-text variants fit identical word/character vocabulary and IDF on training columns only. They use word unigrams/bigrams and boundary-aware character 3–5-grams over normalized headers and bounded first-20 unique value samples. Their classifiers use six text features or those features plus the four original rule features. The header-only ablation retrains representation/classifier without value text and uses two features. Normalization/sampling/tokenization and document/vocabulary bounds are fixed before test evaluation.

Tests compare tokenization with the installed scikit-learn analyzers, exercise Unicode/acronyms/camel-case/duplicate headers, sampling/truncation/deduplication, known TF-IDF weights, zero/OOV vectors and cosine normalization. Actual fits verify vector, pair-feature and final-probability parity. Strict JSON export/loading rejects malformed versions, feature order/dimensions, coefficient/vocabulary shape mismatches, duplicate terms, invalid/nonfinite IDF, analyzer roles, overlapping train/development provenance, altered checksums/implementations, unknown properties, non-JSON and oversized files. Stable sigmoid and feature range checks are retained.

Changed development text and malformed test labels leave fitted vocabulary/IDF/classifier weights unchanged; the trainer parses only train/development splits. The header-only model's vocabulary excludes sampled instance tokens. Corpus changes during fitting invalidate publication. Existing run directories are not overwritten. Model vocabulary may contain sensitive source tokens even though diagnostics omit raw values/vocabulary; weights and artifacts remain local.

## Deterministic vocabulary correction

The user's initial Mac run passed all 433 tests but reported full-text/combined test F1 0.716/0.710, versus the initial Linux reference 0.718/0.717. Header-only and the six original controls matched. A train-only audit identified a real ambiguity: 4,334 word terms tie at raw frequency two for 345 remaining slots; 192 character terms tie at frequency 18 for 133 slots. The installed library's pruning delegates equal-frequency ordering to NumPy's default argsort, which does not guarantee tie order. This can contribute to environment-dependent vocabulary selection; the exact cause of the old Mac artifacts is not proven from pasted scores alone.

New fits choose raw term frequency descending and Unicode lexicographic ties before calling the vectorizer with an explicit indexed vocabulary. They bypass library frequency pruning entirely and report selected-term hashes, tie counts and policy. Tests cover tied cutoff membership, document-order independence, raw-frequency selection, uncapped vocabularies, invalid limits and actual fitting with explicit vocabularies/max_features=None. No test labels or hyperparameter search select the tie policy. Existing exported models remain valid; input/feature inference hashes and loader semantics are unchanged. Original run artifacts are preserved and corrected fits use new directories.

The full-text and combined word selection hash is `cebedf200188f3881e8f1bf6c529968ad5378c0fcc945e419fda0dce9791dbc4`; character hash is `8f5359ef297f5b2ee5c6b88639686fca1593f0510f2569ab12573a895a5504ca`. These are token-list hashes, not model definition hashes. They help distinguish representation drift from numerical/environment differences; they do not guarantee identical optimization across every library/platform.

## Corrected frozen experiment

The real run uses Python 3.12.14, scikit-learn 1.8.0 and NumPy 2.3.5. All classifiers use fixed C=1/LBFGS/1,000 iterations, balanced candidate-class sample weights and seed 42. Vocabulary/IDF and supervised parameters fit train only (1,055 explicit labels); the 322 development labels select thresholds by F1, then precision, then higher threshold on a fixed 0.05 grid.

Definitions frozen before V1.3 test scoring:

| Model | Threshold | Definition SHA-256 |
| --- | ---: | --- |
| TF-IDF full text | 0.75 | `57aa46c4acfa4a21e24d367bcd3663764141fd32e31eeb5499b6b42a04a4a972` |
| TF-IDF + rules | 0.65 | `2e1568ba4752168963f445076a842a78ca35282243e9680520bbd8235e9f692d` |
| TF-IDF headers | 0.35 | `7771299af77cb808106f000b67c927404444142c8278e431ec0f06e08bb125bc` |

The existing archive SHA-256 remains `e3c5f4c4313ac7c000f9c6531383a6d21e56658378c2698f5ff757688feda7e7`. Both source/target byte-role checks and the original two explicit exclusions are retained. Default test evaluation still blocks before reading test labels when overlap exists. The resulting population remains 87 pairs, 205 positive labels, 1,034 negative labels and 1,169 unknown candidate pairs. Unknown pairs do not enter supervised loss or labeled metric denominators.

| Method | Precision | Recall | F1 | Labeled TP / FP | Unknown positive proposals |
| --- | ---: | ---: | ---: | --- | ---: |
| Boosted-tree baseline | 0.816 | 0.561 | 0.665 | 115 / 26 | 10 |
| TF-IDF full text | 0.755 | 0.678 | 0.715 | 139 / 45 | 53 |
| TF-IDF + rules | 0.707 | 0.717 | 0.712 | 147 / 61 | 60 |
| TF-IDF headers | 0.705 | 0.629 | 0.665 | 129 / 54 | 40 |

The original six methods' source/target indices, labels, scores and decisions match the complete saved V1.2 test JSONL prefix byte-for-byte. This extends a previously inspected public benchmark; it is not a fresh final research holdout. The combined model increases recall/proposals without improving F1 over pure full text in this run. No statistical significance, broad generalization or universally superior model is claimed.

## Runtime, allocations and packaging

Scoring timing is collected before a separate optional tracemalloc replay. Replay predictions must equal the first pass. Existing external allocation traces are preserved and marked unavailable for this measurement. Tests exercise mixed old/new model loading, all nine methods, default overlap rejection, unchanged partial-label denominators, unconfirmed output, model size reporting and allocation trace behavior. Model/corpus rechecks and earlier invalid-input/no-overwrite contracts remain active. No MongoDB operation is attempted during training/evaluation.

On the corrected test run, full-text/combined artifact sizes were 403,258/403,475 bytes, versus 115,998 bytes for boosted trees. Their fresh Python scoring allocation peaks were approximately 12.64/12.89 MiB versus 0.59 MiB. These exclude already loaded model state, shared parsed/profiled data and native allocations. They are not total resident RAM per model. Text timing includes additional bounded CSV/text preparation, while shared initial parsing/profiling and metrics are excluded. Process RSS includes all models/imports/cases over the process lifetime; none of these measurements is database throughput or observed human review time.

All 57 wheel application files match final source bytes. Fresh processes import only the extracted wheel outside the source tree and evaluate nine methods on the 18-pair/322-label development split with both the original 001 models and corrected 002 models. The original and corrected full-text development F1 values replay as 90/122 and 90/121 respectively. Ordinary evaluation blocks sklearn/numpy/joblib/pickle imports. Allocation mode blocks ML imports and pickle load/loads; Python's standard memory profiler may import pickle internally, but no serialized model payload is deserialized through it. An invalid MongoDB URI remains unused. The optional profiler is imported only when requested.

The existing DOM harness retains search/pages after 100, filtered downloads, full-batch scope, stale-response guards, schema/unique gates, pipeline restoration/transfer and safe text rendering. Only UI version labels changed; a rendered-browser visual walkthrough was not performed.

## Limits

These are classical lexical NLP models, with no pretrained semantic embeddings or transformer training. Exact-byte/pair-ID checks cannot prove independent source families or detect all semantic derivatives. Partial annotations and independent pair classification differ from complete source mapping or global one-to-one assignment. Scores are uncalibrated, all proposals require review, and increased recall comes with additional false-positive/unknown inspection volume.

No raw corpus, learned vocabulary, weights or run outputs are committed. No Atlas writes or live integration-suite runs were performed. No production-model integration, row-conversion/type ground truth, database schema/index optimization or representative workload benchmark is introduced. The source/table/label budgets remain, with additional text/model bounds documented in `UPGRADE-v1.3.md`. Commands are synchronous/in memory without worker timeouts; final filesystem errors can leave an incomplete new output directory. Hashes detect changes without authenticating label/model authorship.

Two upstream warnings remain in this environment: AnyIO/pytest CallSpec2 and Starlette/HTTPX. See `UPGRADE-v1.3.md` for installation, commands, full results, limits and metric definitions.
