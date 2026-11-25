# Verification for Docify 1.5.0

Based on merged V1.4 main commit `83d12ac5183f6b74bbb6ad6c8a00f85ea755bde8`, tree `a3d75a9260c054244a3aa21835f48974aec20eda`. V1.5 is a separate draft change for review. Publication overlays the remote base tree and preserves its legacy entries. No raw datasets, encoder weights, learned heads or experiment outputs are committed.

## Checks actually performed

| Check | Result |
| --- | --- |
| Full Python suite with optional learners and prepared real encoder | 523 passed |
| Opt-in native MongoDB tests | 8 skipped; no dedicated test URI supplied |
| New benchmark/protocol tests | 48 passed, included in the full total |
| JavaScript syntax | All nine scripts passed |
| Local API/DOM harness | Passed with bundled synthetic data; no MongoDB writes |
| Frozen real WDC development suite | All 11 methods, five measured repetitions in each of both modes, one discarded warmup per warm worker |
| Repetition/mode prediction checks | Identical decisions and scores across all measured repetitions |
| Legacy development prediction parity | All 3,542 labeled rows identical, maximum score difference zero |
| New development diagnostic coverage | 5,665 candidate rows, including all unknown pairs across 11 methods |
| Saved V1.4 development and test error analysis | Audited counts and original metric denominators reproduced without model inference |
| Synthetic reservation/protocol workflow | Successful release, pending-label rejection, leakage checks, malformed-label failure, timeout and persistent exposure ledger tested |
| Wheel metadata | Version 1.5.0 and `benchmarks`/psutil optional dependency verified |
| Wheel source integrity | All 65 application modules/assets match tested source bytes |
| Extracted-wheel compatibility | All seven frozen models load; saved development analysis reproduces outside the source checkout |
| Extracted-wheel actual inference | All 11 methods scored the disclosed 87-pair WDC regression subset, including real local MiniLM |
| Git whitespace check | Passed |

The full suite explicitly uses `DOCIFY_TEST_ENCODER` and `ORT_DISABLE_TELEMETRY=1`. Without the prepared encoder, its one native-encoder smoke test is skipped. There is one upstream AnyIO/pytest deprecation warning. No rendered-browser walkthrough or live MongoDB benchmark was performed. The DOM harness initially could not reach a server launched in a separate execution session; the completed check starts the server and harness together, waits for readiness and cleans up its temporary local state.

## Frozen compatibility and real repeated development experiment

No inference, feature extraction, training, threshold selection or model-fingerprint source was changed. The original five classical/lexical models and two semantic heads load unchanged. The pinned encoder remains revision `1110a243fdf4706b3f48f1d95db1a4f5529b4d41`, ONNX SHA-256 `6fd5d72fe4589f189f8ebc006442dbb529bb7ce38f8082112682524616046452`, tokenizer SHA-256 `be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037`. Its two files total 90,871,461 bytes. Inference uses local verified files with telemetry disabled before ONNX Runtime import and one numerical-library thread.

The archive SHA-256 stays `e3c5f4c4313ac7c000f9c6531383a6d21e56658378c2698f5ff757688feda7e7`. Development uses 18 table pairs, 3,828 instance rows, 322 explicit labels (59 positive, 263 negative) and 193 unknown candidate pairs per method. No training or test-driven selection occurs.

The completed development run uses 66 isolated workers: five fresh workers and one warm worker per method. Each warm worker has one discarded warmup and five measured repetitions. Every method/mode has five measured scoring samples; all scores and decisions match the first canonical pass. All 11 quality counts/ratios also match the saved V1.4 development output exactly. The run took approximately 401 seconds overall on the validation host.

| Method | Development F1 | Labeled FP / FN | Unknown proposals | Cold median scoring, seconds | Warm median scoring, seconds | Maximum scoring-window RSS, MiB |
| --- | ---: | --- | ---: | ---: | ---: | ---: |
| gradient-boosting | 0.559 | 8 / 33 | 10 | 0.0509 | 0.0513 | 31.42 |
| tfidf | 0.744 | 17 / 14 | 8 | 0.0544 | 0.0488 | 35.85 |
| tfidf-rules | 0.736 | 20 / 13 | 11 | 0.1040 | 0.1040 | 35.91 |
| semantic | 0.677 | 25 / 16 | 10 | 14.3750 | 14.2740 | 590.03 |
| semantic-rules | 0.689 | 21 / 17 | 9 | 14.6034 | 14.0258 | 594.00 |

Environment: Python 3.12.14, NumPy 2.3.5, scikit-learn 1.8.0, ONNX Runtime 1.32.0, tokenizers 0.23.3 and psutil 7.2.2; Linux x86-64 validation container reporting AMD EPYC 9V45, nine logical CPUs/affinity entries and approximately 10.45 GB host-visible RAM. Available cgroup files are reported without assuming host counts equal container limits. Worker numerical-library thread limits are one.

These measurements validate the instrumentation on a shared development host. Other verification work ran during portions of this check, machine load/thermals were not controlled, and these figures should not be presented as a controlled performance study. They are not the user's Mac measurements. Re-run the documented command on an otherwise idle machine before using latency/memory claims in a paper. Full distributions, setup/substage timings, worker environments and sample counts stay in local output. The run plan SHA-256 is `1e864dca520c3a8588b40e6a9694238e376150c0cba015a3276b0911eeb3df7a`; summary file SHA-256 is `4c3c04d10fe81d91d25feeea887c093cc764738184972d575a4c661f3fdf3395`.

Cold means a new Python process/session, not flushed filesystem caches. Warm reuses loaded corpus/profiles/model/encoder but computes fresh text/features/embeddings on every pass. Scoring time excludes loading, profiling, encoder construction, metrics and diagnostics. Those setup stages are recorded separately. This differs from V1.4's timing scope, so smaller raw V1.5 stage numbers do not establish an algorithmic speedup. Sampling current RSS every 20 ms plus boundaries includes native pages and loaded state but can miss short spikes. Linux current-image VmHWM and potentially inherited resource lifetime peaks are separate audit fields; lifetime high-water values are not used as primary measurements. RSS is total resident state during the selected window, not incremental model RAM.

## Error analysis and regression scope

Saved V1.4 test analysis preserves 87 evaluated table pairs and 1,239 explicit labels after the two already documented overlap exclusions. TF-IDF has 139 TP / 45 FP / 66 FN, and semantic/rules has 150 TP / 56 FP / 55 FN. They disagree on 76 labeled decisions: each agrees with reference labels in 38 of those cases. Different F1 values can coexist with equal labeled accuracy because positive/negative error distributions differ.

The new exploratory paired table-pair bootstrap, seed 42 and 2,000 Python `random.Random` resamples, gives an observed semantic/rules minus TF-IDF F1 difference of approximately 0.0153 with percentile endpoints approximately [-0.0302, 0.0654]. This includes zero. It is descriptive, assumes independent clusters without proving independence, omits training-seed uncertainty and multiple-comparison adjustment, and does not establish significance. It uses a different RNG from the paper's prior NumPy analysis. Partial unknown pairs never enter error denominators.

Legacy JSONL saved only labeled details. The analysis explicitly marks unknown details unavailable while retaining the original aggregate proposal totals; empty unknown-detail exports must not be interpreted as zero proposals. New suite outputs record every candidate. Types in new diagnostics are inferred evidence, not type ground truth. HTML escapes input text and uses no scripts/external assets; CSV formula-prefix strings are escaped. Detailed reports contain source headers and local paths and should be reviewed before sharing.

The extracted-wheel regression run explicitly uses `--test-purpose regression --overlap-policy exclude`, one cold repetition, all seven frozen heads and four controls, and the real local encoder. It is an inference/package compatibility check, not a repeated test performance study. The official selected population and exact exclusions remain visible. Previously examined WDC test data is not an untouched final holdout, and it was not used for V1.5 model selection.

## Independent corpus and release workflow

No actual independent second corpus or new reference labels have been acquired, independently reviewed or evaluated in this release. Successful/error release checks use small, explicitly synthetic engineering fixtures. The new workflow supports a future researcher-curated corpus in the existing WDC-shaped paired-CSV archive format with namespaced IDs, declared source/target lineage groups, source/label provenance and supplied reference corpora. It is not a generic adapter for arbitrary public dataset formats.

Reservation validates hashes/group separation/cross-role exact-byte overlap without parsing annotations. Freeze rejects pending-review labels and records exact model files, thresholds, baseline and labeled-pair policy. Release revalidates identity/group/reference records and training/selection overlap, permits no exclusions, and exclusively writes an exposure ledger before workers may parse test annotations. Concurrent/second releases are refused. Failed or interrupted scoring stays exposed and retains a failed run-state/logs; it does not restore freshness. A checksum identifies accidental changes, not researcher authenticity. Other commands/direct local file access or edited/copied reservations can bypass this procedural workflow; actual independence, prior exposure, licensing and annotation quality still need a research record.

Use development diagnostics for later optimization. Production learned-model integration, independently labeled row-conversion evaluation, human review time, database schema/index quality and real MongoDB workloads remain future work. Prior V1.4 experimental details remain available in the V1.4 commit history and upgrade guide.
