# V1.3: lexical NLP, combined matching and an input ablation

V1.3 adds three offline WDC pair matchers. They use classical TF-IDF text representations with a supervised logistic classifier. They do not use a pretrained transformer or semantic embeddings. This establishes a reproducible lexical NLP baseline for later semantic-model experiments.

| Model name | Inputs and classifier features |
| --- | --- |
| `tfidf` | Column headers and sampled values; six word/character TF-IDF cosine similarities |
| `tfidf-rules` | The same six similarities plus the original four rule features; ten features total |
| `tfidf-headers` | Header-only input ablation; two word/character cosine features |

The header-only variant retrains its vocabulary, IDF and classifier using headers alone. It is an input ablation, not a feature drop with an otherwise identical fitted vocabulary. The full text and combined variants share identical vocabulary/IDF when fitted on the same train data/environment.

The production interface, mapping confirmations and MongoDB write gates retain their existing behavior. New models remain offline and every proposed pair is unconfirmed. The pair protocol, sampled labels, unknown-pair handling and explicit duplicate exclusions introduced in V1.2 are preserved. Raw datasets, learned vocabulary, model weights and run outputs are not published with the code.

## Install the review branch

V1.3 is a separate draft based on merged V1.2 main. Save local code changes before switching:

```bash
git fetch origin
git switch --track origin/codex/v1.3-nlp-matchers
source .venv/bin/activate
python3 -m pip install -e '.[dev,models]'
python3 -m pytest -q
```

If the branch already exists locally, use `git switch codex/v1.3-nlp-matchers`. The expected application version is 1.3.0. No additional NLP dependency, downloaded model or external inference service is needed. Training uses the existing optional scikit-learn extra; frozen JSON inference uses normal application dependencies only. Keep your existing `.env` and local run directories.

## Update after the initial V1.3 test

If you already tested V1.3, update the same review branch:

```bash
git fetch origin
git switch codex/v1.3-nlp-matchers
git pull --ff-only origin codex/v1.3-nlp-matchers
```

Keep all `001` models/reports as the original experiment. The commands below use fresh `002` directories. Stored model inference is unchanged, so existing files remain readable and replay their original predictions.

The initial text fits delegated capped-vocabulary selection to the library. A train-only audit found 4,334 word terms tied for the last 345 slots and 192 character terms tied for 133 slots. The underlying NumPy default sort does not guarantee equal-value order. This is a plausible contributor to the reported Mac/Linux score drift; the exact old Mac cause is not proven without its artifacts/environment. New fits explicitly rank raw training term frequency descending, break ties by Unicode lexicographic order and assign selected term indices lexicographically. No development/test text or labels choose the vocabulary. This removes cutoff ambiguity without promising bit-identical numerical optimization across all environments.

Training stdout now includes `vocabulary_sha256`; `training-report.json` records the policy, cutoff/tie counts and selected-term hashes. Compare those hashes and dependency versions if results differ. The reference full-text/combined hashes are `cebedf200188f3881e8f1bf6c529968ad5378c0fcc945e419fda0dce9791dbc4` (word) and `8f5359ef297f5b2ee5c6b88639686fca1593f0510f2569ab12573a895a5504ca` (character). Counts/hashes omit raw vocabulary tokens. See the [NumPy sort-stability contract](https://numpy.org/doc/stable/reference/generated/numpy.argsort.html).

## Keep the V1.2 baseline

These commands use the exact paths from the completed local V1.2 walkthrough:

```text
benchmark-runs/wdc-main-001/manifest.json
model-runs/wdc-main-logistic-001/model.json
model-runs/wdc-main-boosted-001/model.json
```

Do not overwrite those models. V1.3 leaves `wdc_data.py`, `inference.py` and the original model feature fingerprint unchanged, so frozen V1.2 models continue to load. The detailed predictions of all six original methods were checked byte-for-byte against the saved V1.2 test output. The new text models have a separate strict `docify.text-pair-matcher` JSON format and fingerprint.

If your paths differ, substitute them throughout the commands. For a fresh installation, use `prepare-wdc` and the two `train-wdc` commands from `UPGRADE-v1.2.md`; keep that new baseline separately. The original uploaded archive has SHA-256 `e3c5f4c4313ac7c000f9c6531383a6d21e56658378c2698f5ff757688feda7e7`.

## Fit the three new models

Every output directory must be new. Increment the suffix for deliberate reruns.

```bash
python3 -m docify.cli train-text-wdc --manifest benchmark-runs/wdc-main-001/manifest.json --model tfidf --seed 42 --output model-runs/wdc-v13-tfidf-002
python3 -m docify.cli train-text-wdc --manifest benchmark-runs/wdc-main-001/manifest.json --model tfidf-rules --seed 42 --output model-runs/wdc-v13-combined-002
python3 -m docify.cli train-text-wdc --manifest benchmark-runs/wdc-main-001/manifest.json --model tfidf-headers --seed 42 --output model-runs/wdc-v13-headers-002
```

Vocabulary and IDF fit on **train columns only**, including columns whose pairs lack annotations. Supervised weights fit only the 1,055 explicitly labeled train pairs. Development text is transformed using that frozen vocabulary; its 322 annotations select the decision threshold. Test labels are never parsed while fitting, and unlisted pairs never become negative examples.

Fixed representation: Unicode NFKC/case folding with acronym/camel-case splitting, punctuation and underscore separation; word unigrams/bigrams and `char_wb` character 3–5-grams; at most 4,096 terms per vectorizer selected by raw frequency descending with lexicographic ties; smoothed IDF, sublinear TF and L2 normalization. Each column supplies a bounded header plus its first 20 unique normalized nonempty values, retaining at most 160 input characters per value and 4,096 normalized characters per document. The header-only model supplies no value text. Sampling follows input order and is recorded, not random.

All classifiers use C=1, LBFGS, 1,000 maximum iterations, balanced candidate-class sample weights and seed 42. There is no hyperparameter search. Development selects F1 on thresholds 0.00–1.00 in 0.05 steps, then breaks ties by precision and higher threshold. Full TF-IDF selected 0.75, combined 0.65 and header-only 0.35 in the recorded run.

Training verifies portable vector weights, pair features and predicted probabilities against scikit-learn within 1e-9 absolute error on train/development data. It exports `model.json`, `training-report.json`, `development-pairs.jsonl` and `report.md`. Reports record feature coefficients, vocabulary counts, sampling settings, thresholds, code/input/model hashes, library versions and fit timing. **The model vocabulary can retain sensitive input tokens:** keep models local even though diagnostics omit raw values and vocabulary. Git ignores the documented run directories.

## Compare nine methods

Run development first, then evaluate test with fixed choices:

```bash
python3 -m docify.cli evaluate-wdc \
  --manifest benchmark-runs/wdc-main-001/manifest.json \
  --model model-runs/wdc-main-logistic-001/model.json \
  --model model-runs/wdc-main-boosted-001/model.json \
  --model model-runs/wdc-v13-tfidf-002/model.json \
  --model model-runs/wdc-v13-combined-002/model.json \
  --model model-runs/wdc-v13-headers-002/model.json \
  --split development --measure-memory \
  --output benchmark-runs/wdc-v13-development-002

python3 -m docify.cli evaluate-wdc \
  --manifest benchmark-runs/wdc-main-001/manifest.json \
  --model model-runs/wdc-main-logistic-001/model.json \
  --model model-runs/wdc-main-boosted-001/model.json \
  --model model-runs/wdc-v13-tfidf-002/model.json \
  --model model-runs/wdc-v13-combined-002/model.json \
  --model model-runs/wdc-v13-headers-002/model.json \
  --split test --overlap-policy exclude --measure-memory \
  --output benchmark-runs/wdc-v13-test-002
```

The existing command accepts up to five distinct frozen models plus its four rule controls. Older one/two-model commands still work. `--measure-memory` is optional and performs a separate scoring replay; omit it for ordinary evaluation. The terminal prints the accuracy table, while `summary.json` contains detailed counts, timing, artifact sizes and optional allocation measurements. `pair-results.jsonl` contains unconfirmed labeled-pair diagnostics. No approved plan is exported.

The two exact train/test source duplicates remain explicitly excluded. Results below use **87 table pairs, 1,239 explicit labels and 1,169 unknown pairs**. Unknown predictions are counted separately, without assuming correctness or including them in labeled precision/F1. This is an adapted independent-pair protocol rather than a complete one-to-one schema assignment or row-conversion test.

## Recorded deterministic-vocabulary comparison

All three corrected definitions and thresholds were frozen before replaying test scoring. The correction changes train-only tie handling, not classifier hyperparameters or threshold selection rules. The test scores had already been inspected during V1.2; these results extend a known public benchmark and are not a newly untouched final research holdout. Further model choices must use train/development evidence, with independent final evidence for stronger paper claims.

| Method | Precision | Recall | F1 |
| --- | ---: | ---: | ---: |
| Exact | 0.902 | 0.224 | 0.359 |
| Name / aliases | 0.810 | 0.498 | 0.616 |
| Original hybrid | 0.730 | 0.527 | 0.612 |
| Logistic regression | 0.819 | 0.551 | 0.659 |
| Boosted trees | 0.816 | 0.561 | 0.665 |
| TF-IDF headers + values | 0.755 | 0.678 | 0.715 |
| TF-IDF + rules | 0.707 | 0.717 | 0.712 |
| TF-IDF headers only | 0.705 | 0.629 | 0.665 |

The name and alias controls remain separate methods in actual reports. The full text model has the best F1 in this single comparison. The combined model finds more labeled positives with more false positives; it does not improve F1 over pure text. No statistical significance or broad generalization is established.

| Selected model | Labeled true positives | Labeled false positives | Unknown positive proposals | Total proposals to inspect |
| --- | ---: | ---: | ---: | ---: |
| Boosted trees | 115 | 26 | 10 | 151 |
| TF-IDF headers + values | 139 | 45 | 53 | 237 |
| TF-IDF + rules | 147 | 61 | 60 | 268 |

Proposal counts measure inspection volume, not observed human review time. The NLP improvements come with more proposals and false positives; they do not establish better database throughput or readiness to replace production rules. TF-IDF is lexical and cannot reliably resolve unrelated synonyms or infer domain meaning without useful token/instance evidence. A pretrained semantic model is a separate future experiment.

## Runtime and memory definitions

`prediction_seconds` measures a first untraced candidate-generation/scoring pass after shared corpus parsing/profiling. Text scorers additionally read bounded CSV column text and prepare TF-IDF inputs during that pass. This is an operational scoring-path comparison, not an isolated algorithm-kernel benchmark. `model_artifact_bytes` is serialized file size, not RAM. `peak_process_rss_bytes` is lifetime memory of the complete process with all loaded models/cases/imports.

With `--measure-memory`, `python_scoring_peak_allocated_bytes` reports the peak fresh Python allocations in a separate scoring replay. Loaded model state, shared parsed/profiled inputs and native-library allocations are excluded. It is **not total resident memory per model**. The replay is checked against the first predictions, its time is separate, and an existing external tracemalloc trace is preserved rather than reset. When another trace is active, the report marks memory measurement unavailable. External tracing can also affect timings.

In the recorded environment, boosted-tree scoring allocated about 0.59 MiB at peak versus 12.64 MiB for full TF-IDF and 12.89 MiB for combined; their artifacts were about 116 KB, 403 KB and 403 KB respectively. These are single-run, scope-limited measurements. The code exposes the definitions and raw numbers so later work can add controlled fresh-process resident-memory and workload measurements.

## Bounds and validation

The original ZIP/manifest/table/label/candidate bounds and cross-role overlap checks still apply. Text collections additionally allow at most 10,000 documents and 8,388,608 normalized Unicode characters (a character count, not UTF-8 bytes) per inference collection and across train/development while fitting. Model JSON is bounded to 2 MiB, with at most 4,096 unique aligned terms/IDF weights per analyzer, finite bounded numeric parameters, fixed feature dimensions/order and strict format/version checks. No pickle, arbitrary modules, external model references or executable payloads are loaded. Checksums detect changes, not provenance authenticity or label correctness.

Inputs and model hashes are checked again before publication. Existing run directories are never overwritten; filesystem failures can leave an incomplete new directory. Commands remain synchronous/in memory without a worker timeout. Exact byte/pair-ID checks cannot establish semantic source-family independence. This benchmark supplies no type or row-conversion ground truth, MongoDB destination behavior or workload/design efficiency evidence.

The full Python suite passed **440 tests**, with eight optional live MongoDB tests skipped. JavaScript syntax, the local API/DOM harness and extracted-wheel inference were also checked; see `VERIFICATION.md`. TF-IDF API/formula references: [scikit-learn TfidfVectorizer](https://scikit-learn.org/stable/modules/generated/sklearn.feature_extraction.text.TfidfVectorizer.html) and [text feature extraction](https://scikit-learn.org/stable/modules/feature_extraction.html).
