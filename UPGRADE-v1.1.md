# V1.1: offline classical matcher experiments

V1.1 adds supervised logistic regression and gradient-boosted trees for field matching. It fits weights from labeled **train** sources, selects a recommendation threshold on **development** sources, and compares a frozen JSON model against the four existing rule methods. The web interface continues to use the existing rule matcher. Models do not approve mappings or write to MongoDB.

These learners rank candidate source/target fields using the same four existing signals: name similarity (including schema/canonical aliases), token overlap, type compatibility and value-pattern compatibility. This is not an NLP model, a trained type-inference model, an index advisor or a database workload optimizer. NLP and rules/NLP combinations are subsequent experiments.

## Install the review branch

From your existing checkout, with local work committed or saved:

```bash
git fetch origin
git switch --track origin/codex/v1.1-offline-training
source .venv/bin/activate
python3 -m pip install -e '.[dev,models]'
python3 -m pytest -q
```

If you already have this local branch, use `git switch codex/v1.1-offline-training` instead. V1.1 is a separate review branch until merged. Keep your working `.env` and database settings. The `models` extra installs scikit-learn; ordinary ingestion and frozen JSON inference do not require it. Training tests skip when scikit-learn is absent. Python 3.11+ is required.

## Run the engineering demo

The included manifest reuses the original smoke fixtures with their original source-family identities: orders and devices train, staff development. Two separately handwritten scenarios, books and weather, exercise the test split. There are two training groups (11 fields, 11 records, 50 candidate pairs), one development group (7 fields, 5 records) and two test groups (12 fields, 9 records). All five are synthetic. Related real sources and their variants must stay in one split.

```bash
python3 -m docify.cli train --manifest evaluation/training-demo.json --model logistic --seed 42 --output model-runs/logistic-001
python3 -m docify.cli train --manifest evaluation/training-demo.json --model gradient-boosting --seed 42 --output model-runs/boosted-001
python3 -m docify.cli evaluate-model --manifest evaluation/training-demo.json --model model-runs/logistic-001/model.json --split development --output model-runs/logistic-dev-001
python3 -m docify.cli evaluate-model --manifest evaluation/training-demo.json --model model-runs/boosted-001/model.json --split development --output model-runs/boosted-dev-001
python3 -m docify.cli evaluate-model --manifest evaluation/training-demo.json --model model-runs/logistic-001/model.json --split test --output model-runs/logistic-test-001
python3 -m docify.cli evaluate-model --manifest evaluation/training-demo.json --model model-runs/boosted-001/model.json --split test --output model-runs/boosted-test-001
```

Every output directory must be new. Use a new run suffix for subsequent runs. Existing experiments are never overwritten; `model-runs/` and `evaluation-runs/` are ignored by Git. Open each run's `report.md` and JSON diagnostics. The demo test scenarios are software fixtures, not an untouched final research benchmark. Do not change model choices in response to their scores and then claim held-out research accuracy.

Training outputs:

| File | Contents |
| --- | --- |
| `model.json` | Bounded JSON parameters, feature hash, selection policy, train/development identities and checksum |
| `training-report.json` | Candidate class counts, fixed hyperparameters, weighting, 21 threshold trials, development metrics, prediction parity, versions, fit time and process peak RSS |
| `development-fields.jsonl` | Per-field selected-policy diagnostics; every suggestion unconfirmed |
| `report.md` | Short run explanation |

Evaluation outputs `summary.json`, `report.md`, `field-results.jsonl` and `row-results.jsonl`. They compare the frozen learner with `exact`, `name`, `aliases` and `hybrid` on identical selected cases. The older `evaluate` command remains available for the four rules and candidate export.

## Read results correctly

Mapping metrics include accuracy, mapped/unmapped accuracy, precision, recall, F1, recall at three, high-confidence precision/coverage, review flags and corrections. Denominators are explicit; undefined values are `null`. All methods retain the existing, untrained type inference; its reported accuracy is a control, not evidence of learned type prediction.

Conversion is measured twice: the **oracle** uses labeled mappings, while each method uses its own predicted mappings. Predicted conversions run solely in memory, without enforcing suggestion review flags, to expose potential end-to-end mistakes. They do not export approved plans or authorize writes. Mapping collisions block that case's diagnostic conversion; its records remain in `all_record_accuracy` and are shown under `mapping_review_required_records`. Also inspect conversion coverage, incorrect accepted documents, unsafe acceptances, unexpected rejections and mismatch paths. A perfect oracle result does not imply that learned mappings are correct.

The initial engineering run with scikit-learn 1.8.0 and seed 42 produced:

| Method | Correct test fields | Correct predicted-conversion records, including blocked records |
| --- | --- | --- |
| Logistic regression | 8/12 | 0/9 |
| Gradient-boosted trees | 10/12 | 4/9 |

The four rule controls scored 3/12 through 9/12 fields; oracle conversion matched 9/9 expected rows. Unfamiliar labels, irrelevant numeric fields, mixed types and ambiguous targets expose failures intentionally. This tiny sample establishes that the experiment machinery runs and reports errors. It does not establish superiority, deployment readiness or paper-quality generalization. Models remain offline.

An evaluation exits 0 when the experiment completes, even if a predicted method makes mistakes. Oracle conversion disagreement exits 1 **after** publishing diagnostics; malformed inputs, overlap, missing dependencies and other invalid runs exit 2. Training can complete with a review-only fallback; inspect its policy rather than interpreting exit 0 as model acceptance.

## Training and review policy

Training requires train and development cases, at least two distinct training groups and source byte hashes, complete unique field/row labels, an explicitly unmapped field in both splits, and positive/negative candidate pairs. Every target is considered for each source field. Positive labels come only from the curator's expected field target; an explicitly skipped source gives all-negative pairs. Row labels are structurally validated; fitting uses field labels, not row outcomes. Oracle evaluation checks row-label consistency separately.

Logistic regression uses C=1, LBFGS and at most 1,000 iterations. Boosted trees use 60 stages, depth two, learning rate 0.1, minimum leaf size two and zero initial raw score. Both use balanced candidate-class weights, a recorded seed and one numerical-library thread. V1.1 has no automatic hyperparameter search or calibration. Exported predictions are checked against the fitted estimator on train/development vectors within 1e-9 absolute error.

The threshold grid is 0.00–1.00 in 0.05 steps. Development selects the most high-confidence coverage meeting `--minimum-precision` (default 0.95), then mapping accuracy, then the higher threshold. Margin below 0.12, weak type compatibility, profile warnings and collisions require review. If no threshold has nonzero qualifying coverage, `review_only=true` abstains on all fields. These scores are **uncalibrated**, and observed development precision is not a guarantee on unseen sources. Suggestions always have `confirmed=false`.

## Prepare real experiments

Use the existing manifest/label format in `UPGRADE-v1.0.md`. Assign source families to train, development and final test before sampling or generating variants. Labels must be independently reviewed. The trainer verifies hashes for every manifest artifact but parses only train/development cases, never test labels. Keep source/schema aliases fixed across compared methods and disclose their curation.

Train and development groups/source bytes cannot overlap. Frozen evaluation also rejects any training group or source hash, including in a different manifest. Test evaluation additionally rejects threshold-selection development groups/source bytes. Development evaluation may reuse selection data and marks `uses_selection_sources=true`. Correct curator grouping is still essential: hash checks cannot identify semantically equivalent derivatives with changed bytes and false group labels.

The NASDAQ pilot remains one development source family despite its five stock files. It is insufficient to train V1.1. You can check frozen-model compatibility against that existing local manifest:

```bash
python3 -m docify.cli evaluate-model --manifest "$HOME/Downloads/Docify_NASDAQ_Pilot/manifest.json" --model model-runs/boosted-001/model.json --split development --output model-runs/nasdaq-boosted-001
```

Its identical headers and previously inspected labels make it a development baseline. Do not move it into the final-test split or treat 506 rows as 506 independent schemas. Collect independently labeled source families across several domains for substantive training and research testing. No uploaded pilot data or trained weights are bundled in Git.

## Artifacts, limits and timing

Models load as strict JSON, never pickle/joblib. The loader checks version/fields, finite numeric ranges, exactly four ordered features, tree reachability/cycles/depth, 2 MiB size, checksum and the `inference.py` feature implementation hash. Trees are bounded to 100 stages, 31 nodes each, depth four. Feature code changes require retraining. Checksums detect accidental changes; they do not authenticate the author or quality of labels/models.

Parser limits continue to apply. Model experiments additionally permit at most 25,000 candidate pairs per case and, per collected split, 50,000 pairs, 100,000 records and 10,000 fields; manifests contain at most 100 cases. Source/schema/label files are bounded and confined to the manifest directory. Inputs and model hashes are checked again before publication. Final filesystem failures can leave a partial newly created directory. These commands are synchronous, in memory and have no per-case subprocess timeout; keep experimental corpora bounded.

Prediction timing includes candidate ranking and a model feature-score cache but excludes parsing/profiling/conversion. Peak RSS is lifetime process memory including imports and all cases, not per-method incremental memory, MongoDB throughput or evidence of faster database design. Use fresh CLI processes and the same corpus/environment for comparisons. Training fit time is separate from total time. Dependency versions are recorded; reproduce the recorded environment when comparing artifacts.

Reports omit raw business document values but retain field names, labels, source filenames/groups and diagnostic paths, which may be sensitive. Keep real inputs/reports/models local. Existing MongoDB integration tests remain a separate, explicitly configured development-database check; the new commands perform no database operations.
