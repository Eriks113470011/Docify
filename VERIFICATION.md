# Verification for Docify 1.4.0

Based on merged V1.3 main commit `29b0d76d8f8e11d7727e80da215b9b2dd323c14b`, tree `0528c169596e67fd1ab88d19a5500b8673778724`. This release is a separate draft change for review. The remote base-tree overlay preserves legacy entries absent from the local checkout. No raw dataset, encoder weights, learned heads or run output is committed.

## Checks actually performed

| Check | Result |
| --- | --- |
| Full Python suite, optional learners and prepared real encoder | 475 passed |
| Opt-in live MongoDB tests | 8 skipped; no dedicated test URI supplied |
| New semantic tests | 35 passed, including the explicit real-encoder test |
| JavaScript syntax | Nine scripts passed |
| Local API/DOM harness | Passed; no MongoDB deployment writes |
| Real pinned encoder download command | Passed, both artifact sizes/hashes verified |
| Actual semantic and semantic-plus-rules WDC fits | Passed on official train/development assignments |
| Fitted/exported probability parity | Maximum absolute error 3.33e-16 for both heads |
| Frozen V1.2/V1.3 models | All five load unchanged; nine-method development scores reproduce |
| Wheel metadata | Version 1.4.0, semantic extra and pinned ONNX Runtime dependency |
| Wheel source integrity | All 60 application modules/assets match tested source bytes |
| Extracted-wheel prior-model inference | All nine development methods pass with sklearn/numpy/joblib/pickle/onnxruntime/tokenizers imports blocked |
| Extracted-wheel semantic inference | Real pinned MiniLM scoring passed outside the source checkout |
| Git whitespace check | Passed |

Ordinary tests do not download weights. The reported full run explicitly supplied `DOCIFY_TEST_ENCODER` and `ORT_DISABLE_TELEMETRY=1`; without a prepared encoder that one real-encoder test is skipped. Synthetic test doubles exercise classifier and evaluation contracts separately; the experimental numbers below use the actual ONNX transformer, never those doubles. The existing native MongoDB skips remain, and a rendered-browser walkthrough was not performed. One upstream AnyIO/pytest deprecation warning remains.

## Representation, isolation and runtime controls

The two new models use exactly the same frozen `sentence-transformers/all-MiniLM-L6-v2` revision `1110a243fdf4706b3f48f1d95db1a4f5529b4d41`, verified ONNX/tokenizer bytes, 384-dimensional vectors, 256-token truncation, attention-mask mean pooling and L2 normalization. Readable header/value/context documents use first-20 distinct nonempty values in order, 160 raw characters per cell, a 512-character header and a 4,096-character document limit. Split budgets cap input documents at 10,000 and text at 8 MiB. Empty evidence is zero; negative cosines are retained. Five semantic features are used alone or appended to the four existing rule features. Position indices preserve duplicate raw headers.

Only logistic heads train: C=1, LBFGS, 1,000 iterations, balanced binary training-class sample weights, seed 42 and one numerical-library thread. Only the 1,055 explicitly labeled train pairs fit the heads; 322 development labels choose thresholds by F1, precision and higher threshold on the fixed 0.05 grid. The pretrained transformer is not fine-tuned, fitted to corpus statistics or adapted using development/test text. Unknown pairs never become negative examples. Training never parses test labels.

Tests cover readable Unicode/camel-case normalization, deduplicated sampling/clipping, duplicate headers, text budgets, negative/empty cosines, stable sigmoid extremes, head dimensions and parity, strict JSON/checksums/version/features/finite values, pinned encoder identity and provenance overlap. Changed development instances and malformed test labels leave head coefficients unchanged. Changes to corpus/model/encoder invalidate publication. Missing encoders and overlap decisions fail before selected test labels are parsed. Outputs never overwrite old runs. Mixed semantic/rule evaluation retains partial denominators, unknown proposal counts, unconfirmed proposals and optional allocation replay. No training/evaluation path calls MongoDB.

The real-encoder test verifies actual file hashes, dimensions, unit norms, truncation, same-runtime deterministic replay and a simple car/automobile versus car/volcano similarity ordering. Independent fake-token/native-output tests verify that padding is masked before pooling and normalization. This is a smoke check of representation behavior, not proof of matching accuracy.

An initial runtime check flagged default ONNX telemetry and automatic review blocked that attempt. No results from it are used. The completed implementation sets the documented process-lifetime `ORT_DISABLE_TELEMETRY=1` switch before importing the runtime, calls its disable API before session construction, and rejects a runtime already imported without the setting. Tests verify the order and rejection. The installed native binary contains the process-lifetime switch. Subsequent actual fits, evaluations and package checks completed with it disabled. Only the explicit preparation command downloads the two public fixed artifacts; semantic inference loads local verified bytes.

## Frozen real experiment

Environment: Python 3.12.14, scikit-learn 1.8.0, NumPy 2.3.5, ONNX Runtime 1.32.0 and tokenizers 0.23.3. Each model/pass uses a fresh one-thread CPU encoder/session and deduplicates text within that pass. There is no cross-model or persistent embedding cache.

The WDC archive SHA-256 remains `e3c5f4c4313ac7c000f9c6531383a6d21e56658378c2698f5ff757688feda7e7`. Train/development remain 71/18 table pairs, with 1,055/322 explicit labels. Actual encoding across train/development processed 2,338 distinct documents counted separately by split and 178,302 tokens after truncation. Each full fit took approximately 121–124 seconds; head fitting took 0.05–0.06 seconds. Encoder overhead dominates.

The model definitions were recorded locally **before test evaluation**, with no test-driven feature/threshold selection:

| Model | Threshold | Definition SHA-256 |
| --- | ---: | --- |
| Semantic | 0.65 | `1a59d80caf756d696d6d1921d783b3e7273292c4d2ac351500fa49311e5770a7` |
| Semantic + rules | 0.65 | `91f007331b7891ff8f23bcdae96ebbe01cf935fa95e5913d8c344d2b81e6b75a` |

| Development method | Precision | Recall | F1 | Labeled TP / FP | Unknown positive proposals |
| --- | ---: | ---: | ---: | --- | ---: |
| Boosted rules baseline | 0.765 | 0.441 | 0.559 | 26 / 8 | 10 |
| Frozen TF-IDF | 0.726 | 0.763 | 0.744 | 45 / 17 | 8 |
| Frozen TF-IDF + rules | 0.697 | 0.780 | 0.736 | 46 / 20 | 11 |
| Semantic | 0.632 | 0.729 | 0.677 | 43 / 25 | 10 |
| Semantic + rules | 0.667 | 0.712 | 0.689 | 42 / 21 | 9 |

Both semantic configurations underperform the frozen full-text TF-IDF model on development. That is a valid experimental result; no improvement is assumed from the use of a transformer.

## Frozen test comparison

Test evaluation preserves the two disclosed exact-byte exclusions: 87 table pairs, 30,272 instance rows, 1,239 explicit labels (205 positive/1,034 negative) and 1,169 unknown candidate pairs. The default overlap policy still blocks before parsing test annotations. All nine prior methods' detailed source/target indices, labels, scores and decisions are byte-identical to the complete saved V1.3 JSONL prefix.

| Test method | Precision | Recall | F1 | Labeled TP / FP | Unknown positive proposals | Total proposals |
| --- | ---: | ---: | ---: | --- | ---: | ---: |
| Boosted rules baseline | 0.816 | 0.561 | 0.665 | 115 / 26 | 10 | 151 |
| Frozen TF-IDF | 0.755 | 0.678 | 0.715 | 139 / 45 | 53 | 237 |
| Frozen TF-IDF + rules | 0.707 | 0.717 | 0.712 | 147 / 61 | 60 | 268 |
| Semantic | 0.659 | 0.737 | 0.696 | 151 / 78 | 39 | 268 |
| Semantic + rules | 0.728 | 0.732 | 0.730 | 150 / 56 | 38 | 244 |

The semantic/rules head has higher observed test F1 than frozen TF-IDF on this continuing benchmark, while pure semantic features underperform it. Combined semantic/rules finds 11 additional labeled positives and also proposes 11 additional labeled false positives, with 15 fewer unknown positive proposals (seven additional total proposals). Unknown annotations are incomplete, so those proposal counts cannot establish total error rates.

Full-text TF-IDF remains the development winner. A model selected solely by development F1 would therefore still be TF-IDF; choosing the semantic/rules model because of these test scores would be test-informed model selection. No thresholds/features were changed after test inspection, and this is not an untouched final research holdout or a significance result.

## Measured test cost and native memory

| Method | Scoring seconds, mixed run | Fresh single-model process peak RSS, MiB | JSON head bytes | Required encoder file bytes |
| --- | ---: | ---: | ---: | ---: |
| gradient-boosting | 0.282 | 40.54 | 115,998 | 0 |
| tfidf | 0.361 | 50.02 | 403,258 | 0 |
| semantic | 112.483 | 585.15 | 40,661 | 90,871,461 |
| semantic-rules | 111.087 | 578.99 | 40,873 | 90,871,461 |

The timing column is from the frozen 11-method test run. RSS is from separate one-learned-model CLI invocations on the same 87-pair population, each also running the four common controls, with no allocation replay. The parent driver used only standard-library modules and stayed below 10 MiB before launching every child. Predictions/metric denominators match the frozen mixed run. An initial driver launched from the already-large mixed-evaluation process produced inherited 594.47 MiB high-water RSS for every child; those contaminated memory readings were discarded and are not used in this table.

Each semantic test pass encoded 2,181 unique nonempty documents and 180,168 tokens after truncation. Native model/runtime allocation makes the full-process semantic footprint much larger than its 40–41 KB JSON head. Encoder artifact sizes exclude installed runtime/library dependencies. These are illustrative single-run process footprints/latencies, including common parsing/import/control overhead, not incremental per-model RAM, cold-start wall times or database throughput. Semantic/rules' higher observed test F1 carries substantially higher compute and memory costs than TF-IDF; pure semantic features do not improve F1 here. Repeated controlled runs and uncertainty estimates remain future research work.

## Measurement scope and limits

Prediction timings precede optional allocation replays. Shared initial parsing/profiling and metrics are excluded. Semantic scoring includes weight verification, session loading, bounded raw CSV/text preparation and a fresh embedding pass. Import state may be warm. Development scoring was about 30.34/29.54 seconds for semantic/combined, versus 0.114 seconds for TF-IDF, on this one run; repeat before making latency claims in a paper.

Development Python scoring allocation peaks were about 116.21 MiB for each semantic variant versus 3.66 MiB for TF-IDF. These include freshly read model bytes but **exclude native ONNX allocations and already loaded corpus/classifier state**. They are not total RAM. Serialized semantic JSON head sizes also exclude the separately required 90,871,461 encoder file bytes. Whole-process peak RSS includes native allocations, imports, parsing, controls and every model evaluated in the process. Separate single-learned-model fresh-process checks are needed for useful footprint comparisons; they still include common overhead and are not incremental model RAM.

The pretrained model card is English-focused; multilingual matching is not validated here. The benchmark retains only partial pair annotations, independent pair decisions and exact-byte/group overlap detection. It does not measure complete source mapping accuracy, row conversion/type accuracy, schema/index design, database throughput, human review time or production model behavior. All proposals remain unconfirmed. Increased unknown proposals mean more review volume, not established false positives. Exact overlap checks do not prove source-family/semantic independence.

This WDC test set has already been inspected in earlier releases and the encoder's pretraining overlap is unknown. This release is a continuing benchmark comparison, not an untouched final research holdout. No significance or broad generalization claim is made. Future research needs another untouched corpus and representative database workloads before making database-efficiency conclusions.

See [UPGRADE-v1.4.md](UPGRADE-v1.4.md) for exact local commands, bounds, optional real-encoder testing and measurement definitions. Earlier lexical/baseline procedures remain in the V1.3/V1.2 guides and repository history.
