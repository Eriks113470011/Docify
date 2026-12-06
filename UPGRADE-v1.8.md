# V1.8 — measurement features as a controlled development experiment

V1.8 adds four portable experimental matchers to test whether explicit units, quantity kinds and qualifiers improve lexical matching. It is stacked on V1.7's external-comparison and development-analysis branch. Existing models, vocabularies, thresholds, application suggestions and MongoDB layout planning retain their behavior. Only the benchmark model dispatcher is extended; the nine legacy feature/training/encoder source files remain byte-identical.

The design follows inspection of development errors, so its results are development evidence. The old WDC test set remains previously inspected regression data and is not used by this training command. This milestone does not acquire or evaluate an independent holdout.

## 1. Update

From the existing Docify checkout:

```bash
git fetch origin
git switch codex/v1.8-measurement-features
git pull --ff-only origin codex/v1.8-measurement-features
source .venv/bin/activate
python3 -m pip install -e '.[dev,models,external]'
```

The existing prepared Valentine resources and frozen TF–IDF model are reused. This experiment does not require an encoder or CBC because the comparison below selects only COMA with values. V1.7's CBC fix is retained for comparisons that include DistributionBased.

## 2. Fit the four fixed ablations

```bash
python3 -m docify.cli train-measurements-wdc \
  --manifest benchmark-runs/wdc-main-001/manifest.json \
  --base-model model-runs/wdc-v13-tfidf-002/model.json \
  --sample-rows 20 --seed 42 \
  --output model-runs/wdc-v18-measurements-001
```

The output contains `feature-design.json`, `run-state.json`, `summary.json` and a subdirectory for each model. Use an experiment only after `run-state.json` says `complete`. Existing output is never overwritten; use a new suffix for another attempt. The base must be the **plain frozen TF–IDF** model trained on the same archive and train/development identities. The artifact can contain vocabulary tokens, so keep learned files local.

| Model subdirectory | Features | Purpose |
| --- | ---: | --- |
| `tfidf-control` | 6 | Same lexical signals, vocabulary and fitting procedure as the new variants, without measurement signals |
| `tfidf-units` | 12 | Six lexical plus six unit signals |
| `tfidf-quantity` | 17 | Six lexical plus eleven quantity/qualifier signals |
| `tfidf-measurements` | 23 | All lexical, unit and quantity/qualifier signals |

The matched retraining control matters: the original frozen model used the older value-sampling training procedure, whereas these four models share the first-20-row window used in the external benchmark. A difference from the original model alone cannot be attributed entirely to new features.

## What the features mean

Unit extraction recognizes explicit metric/imperial length, area, volume and mass spellings, including camel case and square/cubic notation. The six signals distinguish two known units, exact equality, the same dimension at different scales, different dimensions, one missing unit, and ambiguity. They do not convert values. Unknown units are not treated as incompatible units; multiple units, damaged unit words and unsupported compound rates remain ambiguous. This deliberately limited parser is not a complete units ontology.

Quantity signals distinguish recognized count, density, area, length, volume, mass and rate terms. Qualifiers cover aggregation (total/mean/median/min/max), coverage (city/metro/urban/rural) and net/gross. Missing or ambiguous qualifiers are represented explicitly. These header cues are imperfect learned signals, not rules that authorize or forbid a match. There is no list of WDC-specific column-pair exceptions, and generic ontology-label, multilingual and relationship-role improvements are not implemented in this milestone.

The experiment writes a design checksum **before parsing training/development labels**. All four variants reuse the base model's train-only word/character vocabulary and IDF. Each classifier is fitted once on explicitly labeled training pairs, using logistic regression with `C=1`, `lbfgs`, `max_iter=1000` and balanced training weights. Unknown pairs are excluded from training. The exported probability function is checked against scikit-learn within `1e-9`.

Each variant selects its threshold by the same declared development grid, 0.00–1.00 in steps of 0.05, maximizing F1, then precision, then threshold. This is development selection, not an unseen evaluation. No feature or hyperparameter search is performed after observing these results. Both the raw feature weights and all threshold trials are retained.

## 3. Compare against the original TF–IDF and COMA

This six-configuration run compares the old TF–IDF, the four new ablations and COMA with values. It avoids repeating the expensive semantic configurations during this focused experiment.

```bash
ORT_DISABLE_TELEMETRY=1 python3 -m docify.cli benchmark-external \
  --manifest benchmark-runs/wdc-main-001/manifest.json \
  --resources model-runs/valentine-resources-001 \
  --model model-runs/wdc-v13-tfidf-002/model.json \
  --model model-runs/wdc-v18-measurements-001/tfidf-control/model.json \
  --model model-runs/wdc-v18-measurements-001/tfidf-units/model.json \
  --model model-runs/wdc-v18-measurements-001/tfidf-quantity/model.json \
  --model model-runs/wdc-v18-measurements-001/tfidf-measurements/model.json \
  --external valentine-coma-values --baseline valentine-coma-values \
  --split development --sample-rows 20 \
  --repeats 5 --warmups 1 --worker-timeout 600 \
  --output benchmark-runs/wdc-v18-development-001
open benchmark-runs/wdc-v18-development-001/report.html
```

The shared `--sample-rows` must match the new model's stored training window. These models require `benchmark-external`; the historical full-table evaluation/suite and reserved internal holdout commands reject them explicitly. The practical database comparison still accepts its original five model kinds. No new database-design result follows from this matching experiment.

Timing measures whole-split matching, excluding common profiling, imports and model loading. The six-way run gives five fresh cold workers and five measured warm passes per method. RSS is the whole Python worker, not incremental model memory. Use your own machine's completed report for runtime claims; the hosted validation run is not a Mac performance measurement.

## 4. Audit the feature change and the retraining control

Neither analysis command reruns matching:

```bash
python3 -m docify.cli analyze-external \
  --run benchmark-runs/wdc-v18-development-001 \
  --baseline tfidf --method tfidf-measurements \
  --output benchmark-runs/wdc-v18-vs-original-001
open benchmark-runs/wdc-v18-vs-original-001/report.html
```

```bash
python3 -m docify.cli analyze-external \
  --run benchmark-runs/wdc-v18-development-001 \
  --baseline tfidf-control --method tfidf-measurements \
  --output benchmark-runs/wdc-v18-vs-control-001
open benchmark-runs/wdc-v18-vs-control-001/report.html
```

Read precision, recall, false positives and false negatives together. A lower false-positive count can accompany lost correct matches, and a development-selected threshold can change that balance. Check both comparisons, the two single-feature ablations, errors fixed/newly introduced, unresolved proposals, time and memory. An exploratory development bootstrap interval is not a statistically established independent improvement.

## Verification

```bash
python3 -m pytest tests/test_measurements.py -q
DOCIFY_TEST_EXTERNAL_RESOURCES="$PWD/model-runs/valentine-resources-001" \
  python3 -m pytest tests/test_measurements.py -q
ORT_DISABLE_TELEMETRY=1 \
DOCIFY_TEST_EXTERNAL_RESOURCES="$PWD/model-runs/valentine-resources-001" \
DOCIFY_TEST_ENCODER="$PWD/model-runs/minilm-encoder-001" \
  python3 -m pytest -q
```

`VERIFICATION.md` records checks actually completed, the first development outcomes and their limits. All existing model artifacts remain usable without retraining. Threshold-selected development improvements must be checked on an independently frozen evaluation before making generalization or superiority claims.
