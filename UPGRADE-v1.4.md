# Docify V1.4: frozen semantic embeddings

V1.4 adds two offline WDC pair classifiers: `semantic` and `semantic-rules`. Both use a frozen, pretrained MiniLM transformer locally on CPU. A small logistic classifier learns from the explicit training labels; the transformer itself is **not fine-tuned**. The combined variant appends the four existing rule features. The five V1.2/V1.3 models remain compatible and can be evaluated together with the two new models and four rule controls (11 methods).

The review UI, production rule matcher, schema approval, conversion and MongoDB write path retain their existing behavior. These experiments measure **column-pair matching**, not database throughput or schema/index quality.

## 1. Install

From your Docify checkout with `.venv` active:

```bash
python3 -m pip install -e '.[dev,models,semantic]'
export ORT_DISABLE_TELEMETRY=1
python3 -m pytest -q
```

The `semantic` extra adds CPU ONNX Runtime 1.32.0, tokenizers and NumPy. The released runtime has Python 3.14/macOS 14+ ARM64 wheels, suitable for a supported Apple Silicon Mac. `models` is needed to fit the logistic heads; exported head evaluation does not require scikit-learn. Existing rules/lexical evaluation does not require the semantic extra. Backend versions are recorded in every semantic training/evaluation report.

Docify sets `ORT_DISABLE_TELEMETRY=1` before importing ONNX Runtime and calls its telemetry-disable API before creating a session. If another program already imported ONNX without that setting, Docify refuses semantic work and asks for a fresh process. The explicit export above also protects direct runtime imports in your own experiments. This uses the runtime's process-lifetime disable switch, not only the API that may run after an initialization event. See [ONNX Runtime privacy documentation](https://github.com/microsoft/onnxruntime/blob/main/docs/Privacy.md).

## 2. Prepare the encoder once

```bash
python3 -m docify.cli prepare-encoder \
  --output model-runs/minilm-encoder-001
```

This command downloads only two public files, about 90.87 MB total, from [sentence-transformers/all-MiniLM-L6-v2](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2). It requires internet access and no account/key. The exact immutable revision is `1110a243fdf4706b3f48f1d95db1a4f5529b4d41`. No source tables are sent with the download. Subsequent training/evaluation reads local files and does not download anything. The model card describes its Apache-2.0 license and pretrained data sources.

| Local file | Bytes | SHA-256 |
| --- | ---: | --- |
| `model.onnx` | 90,405,214 | `6fd5d72fe4589f189f8ebc006442dbb529bb7ce38f8082112682524616046452` |
| `tokenizer.json` | 466,247 | `be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037` |

Actual bytes are size/hash checked before loading; user metadata cannot redirect model loading. Downloads stage in a temporary directory and reject missing, oversized or altered content. Existing output directories are never overwritten. If preparation fails, fix the connection and retry the same command only if no output directory exists; otherwise choose a new run suffix. Weights are not bundled in GitHub or the wheel.

## 3. Fit both heads using the existing manifest

```bash
python3 -m docify.cli train-semantic-wdc \
  --manifest benchmark-runs/wdc-main-001/manifest.json \
  --encoder model-runs/minilm-encoder-001 \
  --model semantic --seed 42 \
  --output model-runs/wdc-v14-semantic-001

python3 -m docify.cli train-semantic-wdc \
  --manifest benchmark-runs/wdc-main-001/manifest.json \
  --encoder model-runs/minilm-encoder-001 \
  --model semantic-rules --seed 42 \
  --output model-runs/wdc-v14-semantic-rules-001
```

The head fits only 1,055 explicit training labels from 71 table pairs (177 positive, 878 negative), with C=1, LBFGS, 1,000 iterations, balanced binary-class sample weights and one numerical-library thread. Only the 322 development labels from 18 pairs select the threshold: maximize F1, then precision, then higher threshold on the fixed 0.00–1.00 grid with step 0.05. Train/development embeddings are fixed forward passes; there is no corpus fitting, vocabulary adaptation or whitening. Test labels are never parsed by training.

Each new directory contains `model.json`, `training-report.json`, `development-pairs.jsonl` and `report.md`. Exported heads are bounded strict JSON with feature/encoder/provenance checksums; no pickle, raw values or embedding vectors are saved in the head. Diagnostics contain column headers and should remain local if headers are sensitive. Reports include the numerical parity error between fitted and exported probabilities, encoder timing, backend versions and threshold trials.

## 4. Compare development first

```bash
python3 -m docify.cli evaluate-wdc \
  --manifest benchmark-runs/wdc-main-001/manifest.json \
  --model model-runs/wdc-main-logistic-001/model.json \
  --model model-runs/wdc-main-boosted-001/model.json \
  --model model-runs/wdc-v13-tfidf-002/model.json \
  --model model-runs/wdc-v13-combined-002/model.json \
  --model model-runs/wdc-v13-headers-002/model.json \
  --model model-runs/wdc-v14-semantic-001/model.json \
  --model model-runs/wdc-v14-semantic-rules-001/model.json \
  --encoder model-runs/minilm-encoder-001 \
  --split development --measure-memory \
  --output benchmark-runs/wdc-v14-development-001
```

Check that all 11 methods appear and that the nine frozen controls reproduce your V1.3 development metrics. Check the new semantic rows, `semantic_encoder_runs`, model identities and parity reports before looking at test results. Scores are uncalibrated; all proposals require review regardless of threshold.

## 5. Evaluate the frozen test comparison

After freezing both model files and recording their SHA-256 definitions:

```bash
python3 -m docify.cli evaluate-wdc \
  --manifest benchmark-runs/wdc-main-001/manifest.json \
  --model model-runs/wdc-main-logistic-001/model.json \
  --model model-runs/wdc-main-boosted-001/model.json \
  --model model-runs/wdc-v13-tfidf-002/model.json \
  --model model-runs/wdc-v13-combined-002/model.json \
  --model model-runs/wdc-v13-headers-002/model.json \
  --model model-runs/wdc-v14-semantic-001/model.json \
  --model model-runs/wdc-v14-semantic-rules-001/model.json \
  --encoder model-runs/minilm-encoder-001 \
  --split test --overlap-policy exclude --measure-memory \
  --output benchmark-runs/wdc-v14-test-001
```

Expected population: 87 pairs, two explicit byte-overlap exclusions, 1,239 labeled candidate pairs (205 positive, 1,034 negative), plus 1,169 unknown pairs. Without `--overlap-policy exclude`, this archive is deliberately blocked before test annotation parsing. Unknown pairs remain unknown, never negative training examples or metric denominators. Ranking includes all target columns, and pair decisions remain independent rather than one-to-one assignments. Exclusions change the official test population and must be disclosed.

Inspect precision/recall/F1, labeled TP/FP, unknown positive proposals and total proposals requiring review. The unknown proposals are not established errors. The proposal counts are inspection volume, not measured human review time. This WDC test has already been examined in earlier releases, and the pretrained encoder's overlap with WDC is unknown. It is a continuing benchmark comparison, **not an untouched final paper holdout**. Do not tune V1.4 features/hyperparameters using this test result.

## Representation and runtime

For each column, Docify preserves readable Unicode text, splits camel case/underscores, and samples the first 20 distinct nonempty cell strings in input order, clipping each raw cell to 160 characters. Headers are clipped to 512 characters and each document to 4,096 characters. Header, joined-value and `Column: … Values: …` context documents are encoded separately. Position indices preserve duplicate headers. Empty evidence produces an all-zero vector.

The pinned tokenizer truncates each document to 256 tokens. The encoder uses batches of at most 16, CPUExecutionProvider, one intra/inter-op thread, attention-mask mean pooling and L2 normalization into 384 dimensions. Pair features are header/header, values/values, context/context, source-header/target-values and source-values/target-header cosine similarities. Cosines can be negative; no arbitrary learned vocabulary or external remote code is loaded. The combined variant adds name similarity, token overlap, type compatibility and value pattern. Inferred target types are not labeled type truth.

Each split is bounded to 10,000 input documents and 8 MiB of document characters before tokenization, in addition to the existing archive/row/column/candidate budgets. Excess data fails explicitly. Training/evaluation are synchronous local commands; do not close the terminal while they run. Frozen transformer inference is more expensive than the lexical baselines and may take several minutes on CPU. Numerical/backend differences can affect borderline scores; compare reported versions, identities and probabilities rather than assuming every platform is bit-identical.

`prediction_seconds` covers scoring before a separate optional allocation replay. For semantic models it includes weight verification, session construction, CSV/text preparation and fresh embeddings. Each model/pass gets a new session and deduplicates text only inside that pass, so later models do not receive a free shared embedding cache. Encoder load/embedding subtimings and encoded-document/token counts appear in `semantic_encoder_runs`. Python imports may already be warm; these are not cold-start process times. Shared initial parsing/profiling, metrics and allocation replay are outside prediction timing.

**Native ONNX memory is not visible to tracemalloc.** `python_scoring_peak_allocated_bytes` measures only fresh Python allocations, including model bytes read during semantic scoring; it does not represent total RAM. `model_artifact_bytes` measures the JSON head only. Add the separately reported 90,871,461 encoder file bytes when discussing deployable size. `peak_process_rss_bytes` includes native allocations but covers the entire process, all imports/corpus/controls/models, and cannot be split by method in a mixed run.

For a fairer total-process memory comparison, run **one learned model per fresh CLI invocation**, with the same split/overlap policy and no allocation replay. For example:

```bash
python3 -m docify.cli evaluate-wdc \
  --manifest benchmark-runs/wdc-main-001/manifest.json \
  --model model-runs/wdc-v13-tfidf-002/model.json \
  --split test --overlap-policy exclude \
  --output benchmark-runs/wdc-v14-tfidf-process-001

python3 -m docify.cli evaluate-wdc \
  --manifest benchmark-runs/wdc-main-001/manifest.json \
  --model model-runs/wdc-v14-semantic-001/model.json \
  --encoder model-runs/minilm-encoder-001 \
  --split test --overlap-policy exclude \
  --output benchmark-runs/wdc-v14-semantic-process-001
```

Compare each summary's process RSS and its learned model's prediction time. Both still include common corpus/four-control overhead, and imports/library state differ; these are reproducible whole-process footprints, not isolated incremental model RAM. Repeat runs for latency variability before using them in a paper. No result here measures MongoDB efficiency; that needs a separate representative workload experiment.

## Optional real-encoder test

Ordinary tests do not download weights. To also test the real prepared encoder:

```bash
ORT_DISABLE_TELEMETRY=1 DOCIFY_TEST_ENCODER="$PWD/model-runs/minilm-encoder-001" \
  python3 -m pytest tests/test_semantic_matching.py -q
```

This verifies actual hashes, dimensions, unit normalization, bounded tokenization, deterministic same-runtime replay and a simple synonym comparison. Synthetic test doubles separately exercise split isolation, strict export, partial-label metrics, no-overwrite and mutation guards. They are not semantic benchmark measurements. No test writes to a deployment database; the existing opt-in MongoDB tests still require a dedicated test URI.

See [VERIFICATION.md](VERIFICATION.md) for the actual V1.4 measurements and checks.
