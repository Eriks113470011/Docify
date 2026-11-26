# Docify V1.5: repeatable benchmarks and error analysis

V1.5 measures the frozen V1.2–V1.4 matchers without retraining or changing their predictions. It adds isolated repeated experiments, audited labeled errors and baseline disagreements, native-inclusive RSS sampling, static reports, and a procedural reservation/release workflow for a future independent corpus. The learned matchers remain offline experiments. Existing ingestion, MongoDB approval gates and previous commands retain their behavior.

No second real corpus or independently reviewed labels are bundled or claimed. The new reservation workflow accepts a researcher-curated corpus in the existing CSV-pair archive format; it does not acquire, annotate or certify a dataset. WDC's previously inspected test remains regression evidence.

## Install and keep existing models

From your checkout after switching to the V1.5 branch:

```bash
source .venv/bin/activate
python3 -m pip install -e '.[dev,models,semantic,benchmarks]'
python3 -m pytest -q
```

The new `benchmarks` extra provides `psutil` for current-process RSS and hardware information. `models` is needed for training, while existing JSON model inference does not require scikit-learn. `semantic` and your already prepared local encoder are required only for semantic scoring. No inference command downloads weights. Keep `.env`, corpus directories and model directories. No model needs retraining for V1.5.

Optional real encoder test, using your local cache:

```bash
ORT_DISABLE_TELEMETRY=1 \
DOCIFY_TEST_ENCODER="$PWD/model-runs/minilm-encoder-001" \
python3 -m pytest tests/test_semantic_matching.py -q
```

The ordinary suite skips this test without `DOCIFY_TEST_ENCODER`. Native MongoDB tests still require a dedicated test deployment and are unrelated to these offline experiments.

## Start with saved error analysis

Analyze your existing V1.4 development output without loading models or doing inference:

```bash
python3 -m docify.cli analyze-benchmark \
  --run benchmark-runs/wdc-v14-development-001 \
  --baseline tfidf \
  --output benchmark-runs/wdc-v15-development-analysis-001
```

Open the new `report.html` locally. Reports reconcile every saved decision against its frozen threshold and original metric counts/denominators. They contain:

- `errors.csv`: all explicitly labeled false positives and false negatives, with table, positional columns, raw headers, score and inferred types when recorded.
- `disagreements.csv`: each method's decision differences from the chosen baseline, including which method agrees with an explicit label. Unknown outcomes stay unresolved.
- `errors-by-table.csv` and `errors-by-field.csv`: error concentrations by table pair and source column.
- `unknown-proposals.csv`: unknown pairs predicted positive, when candidate details exist.
- `analysis.json`: coverage, audited error/disagreement counts and an exploratory paired table-pair bootstrap.
- `report.md` and self-contained `report.html`: readable quality tables and bounded error previews.

Older `evaluate-wdc` files saved only labeled pair details. Their unknown proposal totals remain available in the quality table, but an empty unknown-details CSV means **unavailable**, not zero proposals. New suite runs save every evaluated candidate, including `label: null`. Inferred types are diagnostic evidence, not type ground truth. Reports never infer row-conversion accuracy or complete mapping accuracy from partial pair labels.

Use development errors to plan improvements. Examining previously seen WDC test diagnostics does not create another independent test set.

## Run all eleven frozen methods repeatedly

This uses the filenames from your earlier runs. Each method runs sequentially, so models do not share runtime sessions or embeddings. Both measurement modes and five measured passes per mode are the default. A warm-session worker performs one discarded warmup before its five measured passes. Semantic passes encode fresh text every time and can take several minutes overall on a laptop.

```bash
ORT_DISABLE_TELEMETRY=1 python3 -m docify.cli benchmark-suite \
  --manifest benchmark-runs/wdc-main-001/manifest.json \
  --model model-runs/wdc-main-logistic-001/model.json \
  --model model-runs/wdc-main-boosted-001/model.json \
  --model model-runs/wdc-v13-tfidf-002/model.json \
  --model model-runs/wdc-v13-combined-002/model.json \
  --model model-runs/wdc-v13-headers-002/model.json \
  --model model-runs/wdc-v14-semantic-001/model.json \
  --model model-runs/wdc-v14-semantic-rules-001/model.json \
  --encoder model-runs/minilm-encoder-001 \
  --split development --baseline tfidf \
  --repeats 5 --warmups 1 \
  --output benchmark-runs/wdc-v15-development-001
```

Four rule controls run automatically. Repeat `--model` for one to seven distinct learned model kinds. For a quick setup check, use only the TF-IDF model, `--repeats 1 --mode cold-process`, and a separate output directory. For warm-only measurements choose `--mode warm-session`. Repeat `--mode` to select both explicitly. `--worker-timeout` defaults to 300 seconds per pass plus startup allowance; raise it for a slower machine. The command enforces bounded repetitions (1–20), warmups (0–5), bootstrap replicates (1–10,000) and HTML error previews (`--detail-limit` 0–2,000).

New outputs additionally include:

| File | Meaning |
| --- | --- |
| `plan.json` | Sealed pre-run corpus, models, thresholds, modes, repetition counts, baseline, implementation hashes and environment |
| `summary.json` | Quality counts, evaluated/official populations, exclusions and all timing/RSS repetitions |
| `results.csv` | One row per method/mode with quality, proposal volume and resource summaries |
| `candidate-results.jsonl` | Canonical scores, labels and decisions for every evaluated pair; no original cell values |
| `workers/` | Requests, responses, logs, setup timings and per-pass checks for isolated workers |
| `run-state.json` | Running, complete or failed; failures retain diagnostic files and never produce a final summary |

Existing directories are never overwritten, including failed runs. Use a new run name. Frozen model/corpus/encoder identities are verified, implementations are hashed, and repeated scores must agree within `1e-9` with identical labels/decisions. Input changes or worker failures stop publication of the final summary. Reports contain local paths and source headers; keep real-data outputs local unless reviewed for sharing. CSV formula-prefix strings are escaped; HTML escapes source text and contains no scripts or remote assets.

## Interpret timing and memory correctly

- **Cold-process:** a new Python process, model and encoder session for each measured repetition. OS filesystem caches are not flushed.
- **Warm-session:** one new worker per method reuses loaded corpus, profiles, model and encoder session through warmups/repetitions. Each pass rebuilds text/features and computes fresh embeddings; no persistent or cross-model cache exists.
- `prediction_seconds` and CPU time cover scoring, excluding model/corpus loading, profiling, encoder construction, metrics and diagnostic serialization. Setup timings and semantic preparation/embedding/classifier subtimings are separate. Lexical preparation remains inside its original scorer.
- Scoring-window RSS samples current resident pages, including already loaded corpus/model/native state. Whole-worker RSS includes setup and reporting. A 20 ms sampler plus explicit boundaries can miss short peaks. Linux VmHWM and `resource` lifetime high-water values are separate audit fields; inherited lifetime peaks are not the primary measurement.
- Warm whole-worker wall time/RSS cover setup, warmups and all repetitions. A cold worker covers one pass. Compare scoring windows across modes; do not treat those whole-worker units as identical.
- Worker wall time includes startup and profiling. All numerical thread controls are fixed to one, ONNX telemetry is disabled before import, and package versions, CPU/RAM, affinity and available cgroup limits are recorded. Thermal conditions and competing machine load are uncontrolled. The sampler adds small common overhead.

These are repeated inference measurements on one machine, not incremental per-model memory, throughput under concurrent load, human review time or database query/ingestion speed. V1.4 timing included encoder construction within its scoring stage, so comparing old/new raw stage times would not establish a speedup. No matching algorithm is optimized in V1.5.

Bootstrap intervals use 2,000 paired table-pair resamples, seed 42, Python's `random.Random`, micro-F1 recomputed from explicit TP/FP/FN and percentile endpoints. They are exploratory, assume independent clusters without establishing that assumption, omit training-seed uncertainty and multiple-comparison adjustment, and do not establish significance. The RNG differs from the paper's earlier NumPy analysis. Repeated timings use the same frozen model, not repeated training seeds. Choose the baseline before running.

## Run WDC test only as a regression

After the development benchmark succeeds, copy and run this complete command from the project root. It uses your existing WDC manifest and model files:

```bash
ORT_DISABLE_TELEMETRY=1 python3 -m docify.cli benchmark-suite \
  --manifest benchmark-runs/wdc-main-001/manifest.json \
  --model model-runs/wdc-main-logistic-001/model.json \
  --model model-runs/wdc-main-boosted-001/model.json \
  --model model-runs/wdc-v13-tfidf-002/model.json \
  --model model-runs/wdc-v13-combined-002/model.json \
  --model model-runs/wdc-v13-headers-002/model.json \
  --model model-runs/wdc-v14-semantic-001/model.json \
  --model model-runs/wdc-v14-semantic-rules-001/model.json \
  --encoder model-runs/minilm-encoder-001 \
  --split test --test-purpose regression --overlap-policy exclude \
  --baseline tfidf --repeats 5 --warmups 1 \
  --output benchmark-runs/wdc-v15-regression-001
```

Options such as `--split` belong to the `python3 -m docify.cli benchmark-suite` command; pasting options alone makes the shell report `command not found`. If this output directory already exists, use a new suffix such as `002`; keep earlier results.

Explicitly disclosed exclusions preserve 87 WDC test pairs and 1,239 labels after removing the two previously identified exact-byte overlaps. `--test-purpose regression` alone still rejects overlaps; exclusion is explicit. The summary also retains the official 89-pair selected population. This test has already been inspected across releases and cannot be renamed an untouched final holdout. Do not change thresholds/features to improve it.

Once complete, open `benchmark-runs/wdc-v15-regression-001/report.html`. For review of measured quality, timing and memory, share `results.csv` and `summary.json` from the development and regression run directories. The console completion summary confirms execution but does not contain the detailed measurements.

## Future workflow: reserve a second corpus

**Skip this section for the current WDC validation.** These are conditional examples for a later experiment after a separate corpus has been acquired, formatted and reviewed. `independent-pairs.zip`, `independent-groups.json` and the `independent-*` directories below are illustrative names, not supplied files. They are not created by the WDC development/regression commands. Do not run `reserve-benchmark`, `freeze-benchmark` or the independent release command until their prerequisite files exist; an initial missing archive means none of its downstream manifests or reservations were created.

First acquire data with appropriate reuse terms and keep its provenance/license record. Have reference correspondences published or independently reviewed. The software cannot supply independent human review. Split by source lineage (publisher/site/schema family) before pairing; never randomly split rows of the same table. Shared lineage belongs entirely in one split across either source/target role. Use namespaced table-pair IDs unlike WDC IDs. Exact-byte checks do not establish semantic independence or eliminate pretrained-encoder contamination.

The adapter currently requires this existing paired-CSV ZIP layout:

```text
train/webtables/<pair-id>.csv
train/dbpedia_tables/<pair-id>.csv
train/train_correspondences.csv
valid/webtables/<pair-id>.csv
valid/dbpedia_tables/<pair-id>.csv
valid/valid_correspondences.csv
test/webtables/<pair-id>.csv
test/dbpedia_tables/<pair-id>.csv
test/test_correspondences.csv
```

`webtables`/`dbpedia_tables` are format directory names; they do not claim the new data actually comes from those sources. Pair IDs use 1–64 ASCII letters, digits, underscores or hyphens. Each table has a CSV header and at least one instance row. Reference CSV headers are exactly `table_name,column_name_left,column_index_left,column_name_right,column_index_right,label`. Indices are zero-based; raw headers must match the table at that index; labels are explicit integers 0/1. Unlisted column pairs remain unknown, never assumed negative. Include every table pair in the annotation listing and all three splits. The existing ZIP/table/row/candidate budgets still apply. This release does not add a generic adapter for other public benchmark formats.

Prepare the archive, copy `evaluation/benchmark-groups.example.json` to a local working file, and replace **all** illustrative case IDs, lineage groups and provenance. It must cover exactly the prepared manifest's pair IDs. A group declaration is a researcher assertion, not a verified source label. Leave `labels_status` as `pending-review` until annotation provenance supports `published-reference` or `independently-reviewed`.

```bash
python3 -m docify.cli prepare-wdc \
  --archive "$HOME/Downloads/independent-pairs.zip" \
  --output benchmark-runs/independent-001

python3 -m docify.cli reserve-benchmark \
  --manifest benchmark-runs/independent-001/manifest.json \
  --groups benchmark-runs/independent-groups.json \
  --reference-manifest benchmark-runs/wdc-main-001/manifest.json \
  --output benchmark-runs/independent-reservation-001
```

Reservation verifies all corpus bytes, exact-byte overlap across source/target roles and splits, declared group separation, and overlap with each supplied reference corpus. Repeat `--reference-manifest` to include other used corpora. Test annotations are hashed but not parsed or scored. Train/select using train/development only, or evaluate the already frozen WDC models for a cross-corpus transfer experiment. Predeclare which experiment it is. For a transfer experiment, freeze the exact models already trained on WDC, e.g.:

```bash
python3 -m docify.cli freeze-benchmark \
  --reservation benchmark-runs/independent-reservation-001/reservation.json \
  --model model-runs/wdc-v13-tfidf-002/model.json \
  --model model-runs/wdc-v14-semantic-rules-001/model.json \
  --baseline tfidf \
  --output benchmark-runs/independent-protocol-001

ORT_DISABLE_TELEMETRY=1 python3 -m docify.cli benchmark-suite \
  --manifest benchmark-runs/independent-001/manifest.json \
  --model model-runs/wdc-v13-tfidf-002/model.json \
  --model model-runs/wdc-v14-semantic-rules-001/model.json \
  --encoder model-runs/minilm-encoder-001 \
  --split test --baseline tfidf \
  --protocol benchmark-runs/independent-protocol-001/protocol.json \
  --repeats 5 --warmups 1 \
  --output benchmark-runs/independent-release-001
```

Freeze rejects pending-review labels and fixes exact model files, thresholds, baseline and labeled-pair policy. Release checks reservation/references again, rejects training/selection/test overlap with no exclusions, then exclusively creates `holdout-exposure.json` **before the first worker can parse test annotations**. Failure, interruption or timeout after release still counts as exposure. Repeated frozen passes inside that single declared release are allowed; a later release of the same reservation is refused. Keep interrupted output as evidence, analyze already saved files where possible, and classify later evaluation as regression. Do not remove the ledger to pretend the holdout is fresh.

This is a procedural guard in the new runner, not access control: legacy commands or direct local file access can inspect test data, and copied/edited reservations can bypass it. Seals identify accidental changes, not authenticate a researcher. Reference files and absolute model/corpus paths must remain available. Actual independence, licensing, label quality, prior human exposure and pretrained contamination require a research record beyond software checks.

## Expected validation

```bash
python3 -m pytest tests/test_benchmark_suite.py -q
python3 -m pytest -q
```

The new tests include actual subprocess scoring, both repetition modes, count/threshold reconciliation, malformed diagnostics, unknown separation, CSV/HTML escaping, current RSS, cross-role leakage, immutable protocol checks, timeouts, and failed releases remaining exposed. See `VERIFICATION.md` for checks actually performed and their scope.
