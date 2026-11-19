# V1.2: real WDC column-pair experiments

V1.2 adds an offline adapter for the **T2D-SM-WH** variant of the [Web Data Commons Schema Matching Benchmark](https://webdatacommons.org/structureddata/smb/). It preserves supplied column indices, positive/negative annotations and official split assignments. The task is column-pair classification and ranking; no row-conversion ground truth is invented. Existing ingestion, V1.0/V1.1 commands, production matching and MongoDB write approvals retain their behavior.

V1.1 and V1.2 have been merged into main. The installation below retains the original V1.2 baseline-branch workflow; `UPGRADE-v1.3.md` covers the newer NLP comparison using the same saved baseline artifacts.

## Install

From your existing checkout, with local changes committed or saved:

```bash
git fetch origin
git switch --track origin/codex/v1.2-wdc-benchmark
source .venv/bin/activate
python3 -m pip install -e '.[dev,models]'
python3 -m pytest -q
```

If the local branch already exists, use `git switch codex/v1.2-wdc-benchmark`. Keep your working `.env`. These benchmark commands do not read database settings or connect to MongoDB. scikit-learn is required for fitting, while frozen pair-model evaluation needs only the normal application dependencies.

## Prepare your downloaded archive

Use the original ZIP, without manually renaming columns, adding labels or reorganizing splits. Adjust the download filename if your browser capitalized it differently:

```bash
python3 -m docify.cli prepare-wdc --archive "$HOME/Downloads/t2d_sm_wh.zip" --output benchmark-runs/wdc-001
```

The command copies the bounded ZIP into the new output directory, generates a pinned `manifest.json`, and writes `audit.json`. It never extracts archive paths. Labels are hashed but **not parsed** at preparation time. Nothing in the uploaded dataset is modified or published to GitHub. The official archive used for the implementation has SHA-256:

```text
e3c5f4c4313ac7c000f9c6531383a6d21e56658378c2698f5ff757688feda7e7
```

Its split counts are:

| Split | Table pairs | Tables | Explicit labeled pairs |
| --- | ---: | ---: | ---: |
| Train | 71 | 142 | 1,055: 177 positive, 878 negative |
| Validation → development | 18 | 36 | 322: 59 positive, 263 negative |
| Official test | 89 | 178 | 1,265: 209 positive, 1,056 negative |

Test label counts above were obtained only after fitting and threshold selection were frozen. Preparation itself reports table counts and byte overlap without inspecting test annotations.

## Two overlap findings

The uploaded archive contains two byte-identical training/test **source tables**, despite distinct pair filenames:

| Training pair | Test pair with identical source table |
| --- | --- |
| `21585935_0_294037497010176843` | `74718406_0_3914457597478137388` |
| `9686394_0_5980699488362107028` | `7929299_0_3253718003116029649` |

The adapter checks exact hashes across both source and target roles, plus pair IDs. Training/development overlap blocks fitting. Test overlap blocks evaluation by default, before test labels are parsed. The explicit `--overlap-policy exclude` option evaluates a subset and reports every excluded pair, its hashes and the reason. It does not edit the official files or silently reassign cases. The supplied archive leaves **87 test pairs and 1,239 labeled correspondences** (205 positive, 1,034 negative) after these two exclusions.

This is an exact-byte check, not proof of independent source families. Related tables with changed bytes, shared origins or semantic duplicates still require curator review. Report this subset separately from the complete official benchmark.

## Fit both learners

```bash
python3 -m docify.cli train-wdc --manifest benchmark-runs/wdc-001/manifest.json --model logistic --seed 42 --output model-runs/wdc-logistic-001
python3 -m docify.cli train-wdc --manifest benchmark-runs/wdc-001/manifest.json --model gradient-boosting --seed 42 --output model-runs/wdc-boosted-001
```

Only supplied training annotations enter the supervised loss. The learner never assumes that unlisted pairs are negative. The training CSV contains a case with two positive source columns for one target; the adapter retains both instead of forcing a one-to-one binding or rejecting supplied pair annotations. Source and target columns are addressed by zero-based index, preserving duplicate headers and non-MongoDB header syntax.

Both models use V1.1's four signals and fixed hyperparameters: logistic regression with C=1/LBFGS/1,000 iterations; 60 boosted trees with depth two, learning rate 0.1, minimum leaf size two and zero initial score. Candidate classes receive balanced weights. Target types are inferred from target instances, with no ground-truth type labels or invented aliases. Raw target headers are normalized for the existing scorer and supplied as their own header aliases. Target instance values are used for type profiling; no semantic embeddings or source/target value-overlap features are added.

The threshold grid is 0.00–1.00 in 0.05 steps. Selection maximizes **development labeled-pair F1**, then precision, then the higher threshold. This differs from V1.1's complete-mapping, high-confidence selection task. Model parameters fit train only; development selects the threshold; test labels are never parsed while fitting. Portable JSON prediction parity is checked against the fitted estimator within 1e-9 absolute error.

Each training directory contains `model.json`, `training-report.json`, `development-pairs.jsonl` and `report.md`. Pair models use the separate `docify.pair-matcher` JSON format; V1.1's complete-mapping loader rejects them. No approved review plans or deployable production mapping configuration are exported.

## Compare all six methods

Evaluate development first. Final-test evaluation should follow frozen choices:

```bash
python3 -m docify.cli evaluate-wdc --manifest benchmark-runs/wdc-001/manifest.json --model model-runs/wdc-logistic-001/model.json --model model-runs/wdc-boosted-001/model.json --split development --output benchmark-runs/wdc-dev-001
python3 -m docify.cli evaluate-wdc --manifest benchmark-runs/wdc-001/manifest.json --model model-runs/wdc-logistic-001/model.json --model model-runs/wdc-boosted-001/model.json --split test --overlap-policy exclude --output benchmark-runs/wdc-test-001
```

Without the explicit test exclusion option, the second command exits 2 for this archive and publishes no results. Never use test results to retune and still describe that same test as untouched. A subsequent model experiment needs a disclosed evaluation protocol and appropriately held-out evidence.

The terminal prints a compact table. Each evaluation writes `summary.json`, `report.md` and `pair-results.jsonl`. Every output directory must be new; change the run suffix for a deliberate rerun. `benchmark-runs/` and `model-runs/` are ignored by Git.

Initial frozen run, scikit-learn 1.8.0, seed 42, both learned thresholds 0.60:

| Method | Precision on labeled pairs | Recall on labeled positives | F1 |
| --- | ---: | ---: | ---: |
| Exact | 0.902 | 0.224 | 0.359 |
| Name | 0.810 | 0.498 | 0.616 |
| Aliases | 0.810 | 0.498 | 0.616 |
| Hybrid | 0.730 | 0.527 | 0.612 |
| Logistic regression | 0.819 | 0.551 | 0.659 |
| Gradient-boosted trees | 0.816 | 0.561 | 0.665 |

These results use the **87-pair subset**, not the complete official test population. The two learners improve labeled-pair F1 over the controls in this one run. No statistical significance, broad generalization or superiority of boosted trees over logistic regression is established.

## Interpret the protocol

All source/target column pairs are scored and ranked, but accuracy/precision/recall/F1 use only explicitly annotated pairs. The evaluated subset has 2,408 possible pairs: **1,239 labeled and 1,169 unknown**. Unknown pairs are excluded from supervised losses and metric denominators. Positive proposals among them are counted separately; they are not presumed right or wrong. For example, boosted trees propose ten unknown pairs, in addition to their 115 true-positive and 26 false-positive labeled proposals.

The four rule controls use their existing candidate scores with a fixed 0.55 cutoff. Each learned model uses its development-selected cutoff. Pair decisions are independent: multiple proposals may share a source or target. This is not a global one-to-one assignment, V1.1's complete-source mapping accuracy, or a direct reproduction of every published WDC baseline protocol. Recall at one/three is the fraction of labeled positive edges found in each source column's ranking, with all target columns considered and ties resolved by target position.

All proposals remain unconfirmed and require human review. Scores are uncalibrated; proposal counts estimate inspection volume, not observed human correction time. The benchmark supplies no expected MongoDB documents, conversion rejection labels, type-inference accuracy labels or database workload. Those remain separate tests, including the existing NASDAQ development pilot and ingestion integration suite.

## Validation and limits

The ZIP is bounded to 32 MiB compressed, 64 MiB declared expanded and 1,000 entries, with at most 10 MiB per member. Unexpected paths/files, traversal, links, encrypted/duplicate entries and malformed ZIP/CSV inputs are rejected. Empty notebook-checkpoint directories in the official ZIP are tolerated; checkpoint files are not imported. Each table retains at most 500 columns/25,000 records; each split allows 100,000 instance rows across both sides and 50,000 candidate pairs, with at most 25,000 candidates per table pair. Manifests permit at most 250 table pairs; training models retain at most 100 train and 100 development identities.

CSV annotation indices, original headers, labels, pair uniqueness and table membership are validated. Raw hashes are pinned and checked again before publication; changing a corpus/model during a run invalidates results. JSON models have strict structure, bounded finite parameters/tree graphs, checksums and a feature implementation hash. Checksums do not authenticate authorship, label correctness or independence. Final filesystem failures can leave an incomplete new directory; previous run directories are never overwritten.

Commands are synchronous/in memory with no worker timeout. Prediction timing includes candidate generation and scoring but excludes parsing/profiling/metrics. RSS is lifetime process memory including imports/all methods, not incremental per-method memory or database throughput. Reports record seeds, dependency versions, code/model/archive hashes and selected/evaluated/excluded counts. They omit raw instance values but retain potentially sensitive field names and source IDs.

The full suite passed **397 tests**, with eight live MongoDB tests skipped because no dedicated URI was supplied. No Atlas writes, NLP model, application-model integration or database design optimization is part of this update. See `VERIFICATION.md` for package and application checks.
