# V1.7 — external schema matching comparisons

V1.7 adds a reproducible research CLI comparison between frozen Docify models and four configurations from **Valentine 1.0.0**: COMA schema-only, COMA with values, Cupid and DistributionBased. It builds on V1.6.1, now merged into `main`. No model retraining is required. The application suggestion workflow and MongoDB planner retain their existing behavior.

This is a matching milestone. It does not implement an external MongoDB designer comparison, a noise generator, a new independent holdout, or automatic production use of experimental matchers. Development results help plan the next experiment; previously inspected WDC test results remain regression evidence.

## 1. Update and install

From your Docify checkout, use a supported Python 3.11 or later environment with compatible native dependency wheels. The supplied semantic encoder requires the existing ONNX/tokenizer dependencies. Install the new optional dependency group even if you already installed the earlier benchmark group.

```bash
git fetch origin
git switch codex/v1.7-external-baselines
git pull --ff-only origin codex/v1.7-external-baselines
source .venv/bin/activate
python3 -m pip install -e '.[dev,models,semantic,external]'
python3 -m docify.cli prepare-external \
  --output model-runs/valentine-resources-001
```

Resource preparation explicitly downloads four SHA-256 pinned NLTK archives (`punkt_tab`, `stopwords`, `wordnet`, `omw-1.4`) and retains both the archives and an extracted-file manifest. Allow approximately 190 MB of disk space. During comparisons the manifest, retained archive checksums and extracted-file hashes are verified again. Existing resource and run directories are never overwritten. If preparation was interrupted, choose a new directory for a fresh attempt.

Valentine 1.0.0's native Python COMA implementation is used; this configuration does not launch the historical Java COMA application. Its NLTK fallback normally calls a downloader even when resources exist. The adapter replaces only that acquisition function with a check against the prepared local bundle; tokenization, linguistic similarity and matching are unchanged. Matching workers do not need to download language resources.

## Apple Silicon CBC compatibility

DistributionBased uses the CBC mixed integer solver. Some PuLP 3.x packages bundle an Intel-only macOS binary; an Apple Silicon Mac can therefore fail with `OSError: [Errno 86] Bad CPU type in executable` even though the small matching fixtures pass. A fixture may never reach the optimization branch that starts CBC.

Install the native Homebrew solver before retrying. V1.7 now tests CBC on a tiny integer optimization before starting any matching workers. It tries the bundled solver and then `cbc` on `PATH`; `--cbc` explicitly selects a binary and disables silent fallback. Installation alone did not redirect the original Valentine implementation, which explicitly requested the bundled solver. The adapter now scopes that binary selection to `PuLP.COIN_CMD` while preserving Valentine's optimization model and arguments (`msg=False`, `options=["RandomS", "42"]`). It does not edit installed packages or substitute another matching algorithm.

```bash
brew install cbc
ORT_DISABLE_TELEMETRY=1 python3 -m docify.cli benchmark-external \
  --manifest benchmark-runs/wdc-main-001/manifest.json \
  --resources model-runs/valentine-resources-001 \
  --cbc "$(brew --prefix cbc)/bin/cbc" \
  --external valentine-distribution --baseline valentine-distribution \
  --split development --sample-rows 20 \
  --mode cold-process --repeats 1 --warmups 0 \
  --output benchmark-runs/wdc-v17-cbc-pilot-002
open benchmark-runs/wdc-v17-cbc-pilot-002/report.html
```

The solver's resolved path, version, binary SHA-256 and successful integer probe are retained in `plan.json` and `summary.json` as `cbc_solver`. Workers verify that identity before and after use. Solver builds can differ between hosts. CBC child-process wall time is included in matching time; Python-worker CPU time and RSS do not include the solver child's CPU or memory.

Keep the failed `*-001` runs as diagnostic evidence. They retain completed worker files but are not complete comparisons, and this update does not automatically resume them. After the CBC-only pilot succeeds, rerun the full commands below with new output names such as `wdc-v17-development-002` and `wdc-v17-regression-002`. Add the same explicit `--cbc` argument to those commands to pin the native solver. Do not combine old timings with the new run or overwrite old directories. The existing prepared NLTK bundle and frozen models can be reused.

Homebrew installation reference: https://formulae.brew.sh/formula/cbc. PuLP solver-path reference: https://coin-or.github.io/pulp/guides/how_to_configure_solvers.html. Valentine 1.0.0 still constrains PuLP below 4.0; upgrading PuLP across that bound is not required for this fix.

## 2. Run an external-only development pilot

Use the existing WDC manifest, not an archive filename invented for a future dataset. This pilot checks installation and output before spending time on repeated runs.

```bash
ORT_DISABLE_TELEMETRY=1 python3 -m docify.cli benchmark-external \
  --manifest benchmark-runs/wdc-main-001/manifest.json \
  --resources model-runs/valentine-resources-001 \
  --split development --sample-rows 20 \
  --mode cold-process --repeats 1 --warmups 0 \
  --output benchmark-runs/wdc-v17-external-pilot-002
open benchmark-runs/wdc-v17-external-pilot-002/report.html
```

All four external configurations run by default. To run one, pass `--external valentine-coma-schema --baseline valentine-coma-schema`, for example. A baseline must be included in the run. Logs are under `workers/<configuration>-<mode>-<number>/worker.log`. A failed worker leaves `run-state.json` marked `failed`; do not report partial results as a completed comparison.

## 3. Compare all five existing Docify models

These filenames match the existing local runs discussed for the project. Check that they exist before running; if your boosted model has another run-directory name, change that one path to its existing `model.json`. The runner verifies model and encoder identities and does not retrain or modify them. The complete Mac commands below explicitly select Homebrew CBC. On other systems, use your CBC executable path or omit `--cbc` for automatic verified selection.

```bash
ORT_DISABLE_TELEMETRY=1 python3 -m docify.cli benchmark-external \
  --manifest benchmark-runs/wdc-main-001/manifest.json \
  --resources model-runs/valentine-resources-001 \
  --cbc "$(brew --prefix cbc)/bin/cbc" \
  --model model-runs/wdc-main-boosted-001/model.json \
  --model model-runs/wdc-v13-tfidf-002/model.json \
  --model model-runs/wdc-v13-combined-002/model.json \
  --model model-runs/wdc-v14-semantic-001/model.json \
  --model model-runs/wdc-v14-semantic-rules-001/model.json \
  --encoder model-runs/minilm-encoder-001 \
  --split development --sample-rows 20 \
  --baseline valentine-coma-values \
  --repeats 5 --warmups 1 --worker-timeout 600 \
  --output benchmark-runs/wdc-v17-development-002
open benchmark-runs/wdc-v17-development-002/report.html
```

Both measurement modes run unless `--mode` restricts them. Keep the machine plugged in and quiet for local timing comparisons, and record the actual environment in the paper. The runner pins common numerical-library thread counts to one and executes workers sequentially. This is not a controlled claim about the hardware used in another paper.

## 4. Explicitly declared WDC regression

Only run the already inspected test split with a regression declaration and the existing overlap exclusion policy. The plan records the excluded table pairs. This command cannot create a newly reserved external holdout.

```bash
ORT_DISABLE_TELEMETRY=1 python3 -m docify.cli benchmark-external \
  --manifest benchmark-runs/wdc-main-001/manifest.json \
  --resources model-runs/valentine-resources-001 \
  --cbc "$(brew --prefix cbc)/bin/cbc" \
  --model model-runs/wdc-main-boosted-001/model.json \
  --model model-runs/wdc-v13-tfidf-002/model.json \
  --model model-runs/wdc-v13-combined-002/model.json \
  --model model-runs/wdc-v14-semantic-001/model.json \
  --model model-runs/wdc-v14-semantic-rules-001/model.json \
  --encoder model-runs/minilm-encoder-001 \
  --split test --test-purpose regression --overlap-policy exclude \
  --sample-rows 20 --baseline valentine-coma-values \
  --repeats 5 --warmups 1 --worker-timeout 600 \
  --output benchmark-runs/wdc-v17-regression-002
open benchmark-runs/wdc-v17-regression-002/report.html
```

## 5. Inspect development errors without rerunning the models

After updating the V1.7 branch, analyze the completed Mac development run directly. This needs only the saved run folder and Docify's normal application dependencies; the command does not open raw datasets, model paths, an encoder or a database, and does not rerun Valentine. The original run is preserved.

```bash
git switch codex/v1.7-external-baselines
git pull --ff-only origin codex/v1.7-external-baselines
python3 -m docify.cli analyze-external \
  --run benchmark-runs/wdc-v17-development-002 \
  --baseline valentine-coma-values --method tfidf \
  --bootstrap-repeats 2000 --detail-limit 100 \
  --output benchmark-runs/wdc-v17-development-errors-001
open benchmark-runs/wdc-v17-development-errors-001/report.html
```

The command audits all saved configurations, then compares the chosen pair. It requires a complete development run with `summary.json`, `plan.json`, `run-state.json` and the full `candidate-results.jsonl`. HTML alone does not contain the candidate-level evidence required for this analysis. A ZIP of those files can be analyzed on another machine without changing the absolute source/model/resource paths in its stored plan, since none of those paths are opened.

| Analysis file | Meaning |
| --- | --- |
| `analysis.json` | Audited counts, paired outcomes, input hashes and exploratory uncertainty |
| `report.html`, `report.md` | Readable comparison; HTML includes bounded example rows |
| `missed-by-method.csv` | Labeled true matches found by the baseline and missed by the compared method |
| `missed-by-baseline.csv` | Labeled true matches found by the compared method and missed by the baseline |
| `extra-false-positives.csv` | Labeled non-matches proposed only by the compared method |
| `baseline-false-positives.csv` | Labeled non-matches proposed only by the baseline |
| `shared-errors.csv` | Explicit-label mistakes made by both methods |
| `errors.csv`, `errors-by-table.csv` | Complete paired known-error rows and per-table outcome counts |
| `unknown-disagreements.csv` | Differing proposals with no supplied truth label; neither method is declared correct |

The analyzer preserves native zero-score proposals and null scores for absent proposals. It checks all methods' candidate identity, labels, complete positional matrices, frozen decision policies, metrics and denominators. It verifies the plan and completed-summary checksums and records input-file hashes. These checks detect inconsistency and accidental changes; self-computed hashes do not authenticate an author and the analyzer does not reproduce matching scores.

Read paired positive and negative outcomes separately. A method can miss a few matches the baseline finds while recovering other matches the baseline misses; its F1 gap can also be driven by false positives. Native COMA scores and classifier scores have different meanings, so do not compare them as calibrated probabilities. Annotation errors or ambiguous ontology mappings still require separate review.

The bootstrap resamples whole table pairs with a fixed seed and reports a percentile 95% interval for the F1 difference. The readable report uses percentage points; raw bootstrap values in JSON use F1 fractions. It is exploratory: table-pair independence is unverified, development has already informed selection, and no multiple-comparison or training-seed uncertainty is included. Use findings to design prospective experiments, not to assert independent improvement.

This command deliberately rejects test/regression runs before reading their prediction rows. Keep model-development decisions on development evidence, retain the existing thresholds, and freeze an independent evaluation before inspecting it. This update does not retrain models, add hand-coded exception mappings, or claim a new holdout has been acquired.

## What is fixed and what is measured

Before parsing the selected evaluation labels, the plan freezes the manifest/archive identities, model definitions and thresholds, encoder identity, dependency versions and Valentine source fingerprint, Docify source hashes, resource identity, input-window hashes, selected CBC executable identity when needed, and measurement settings.

Every compared configuration receives the first `--sample-rows` rows of each table, with cells clipped to 160 characters, before profiling. The default is 20; supported limits are 1–1000. Native per-method normalization and internal limits remain. External random row subsampling is disabled. Raw headers remain unchanged, positional column identity is retained, and ambiguous empty or duplicate headers fail explicitly rather than being renamed silently.

This shared-window protocol differs from the older full-table Docify evaluation. Do not combine a newly measured external result with an old internal result from a different input protocol. Run all compared methods together. The cap is an experimental setting, not a claim that twenty rows always suffice.

| Configuration | Native settings |
| --- | --- |
| `valentine-coma-schema` | `max_n=0`, schema enabled, instances disabled, `delta=0.15`, `threshold=0`, `instance_weight=1` |
| `valentine-coma-values` | Same settings, instances enabled |
| `valentine-cupid` | `leaf_w_struct=0.2`, `w_struct=0.2`, `th_accept=0.7`, `th_high=0.6`, `th_low=0.35`, `c_inc=1.2`, `c_dec=0.9`, `th_ns=0.7`, `process_num=1` |
| `valentine-distribution` | `threshold1=0.15`, `threshold2=0.15`, `quantiles=256`, `process_num=1`, `use_bloom_filters=False` |

Docify retains frozen model thresholds. External configurations retain their native returned-proposal selection; scores below an invented common cutoff are not discarded. Missing external proposals have **null** scores, `returned=false` and `predicted=false`, rather than fabricated zero similarities. A genuinely returned zero score stays a native proposal. No extra global one-to-one assignment is imposed on either side.

| Statistic | Meaning |
| --- | --- |
| Precision | Correct proposed matches divided by proposed matches with explicit labels |
| Recall | Correct proposed matches divided by explicitly labeled true matches |
| F1 | Harmonic mean of precision and recall; all counts and denominators are retained |
| F1 points versus baseline | `100 × (method F1 − baseline F1)`; a difference in percentage points |
| Time reduction % | `100 × (1 − method median time / baseline median time)`; positive is faster, negative is slower |
| Returned-list recall at 1/3 | Fraction of labeled true matches appearing in the first 1/3 actually returned candidates; absent matches count as misses |
| Complete proposal-set accuracy | Available only for tables whose entire candidate matrix has explicit labels |
| Unknown proposals | Proposed pairs without supplied labels; these require review and are not counted as false positives |

An undefined denominator is `N/A`, not zero. Precision and F1 do not silently treat unlabeled pairs as negatives. The comparison measures column matching, not row conversion, user time saved or MongoDB query speed.

Matching time includes method-specific input construction, feature generation, fresh semantic encoding and native external selection. Common table profiling, library imports, model/encoder loading and metric calculation are recorded separately or excluded from that timer. Cold-process mode uses one new worker for each measured pass. Warm-session mode loads once, performs warmups and repeats in one worker; native caches are allowed and semantic embeddings are generated afresh per pass. OS caches remain uncontrolled.

RSS is sampled whole-worker resident memory, not incremental model memory. The report distinguishes scoring-window peaks, whole-worker peaks and full process wall time. Five repetitions in one warm worker give five timing observations but only one independent worker-peak memory observation. Repeated identities, labels, decisions, score availability and scores must agree within the stated tolerance of `1e-9`.

## Output and verification

| File | Contents |
| --- | --- |
| `plan.json` | Frozen comparison protocol and checksum |
| `run-state.json` | Running, failed or complete; completed summary checksum |
| `summary.json` | Counts, metric denominators, repeated timing/memory distributions and scope notes |
| `results.csv`, `report.md`, `report.html` | Comparison and relative differences |
| `candidate-results.jsonl` | Every positional candidate, explicit/unknown label and nullable native score |
| `errors.csv`, `unknown-proposals.csv` | Known errors separated from unresolved proposals |
| `workers/` | Requests, responses, predictions and logs |

Candidate artifacts retain column headers; treat them as project data. Raw cell values are not exported in the comparison reports. HTML text is escaped and spreadsheet formula prefixes are escaped in CSV reports.

```bash
python3 -m pytest tests/test_external_matching.py -q
DOCIFY_TEST_EXTERNAL_RESOURCES="$PWD/model-runs/valentine-resources-001" \
  python3 -m pytest tests/test_external_matching.py tests/test_external_solver.py tests/test_external_analysis.py -q
ORT_DISABLE_TELEMETRY=1 \
DOCIFY_TEST_EXTERNAL_RESOURCES="$PWD/model-runs/valentine-resources-001" \
DOCIFY_TEST_ENCODER="$PWD/model-runs/minilm-encoder-001" \
  python3 -m pytest -q
```

The first test command skips the five opt-in native external tests unless their resource variable is already set. The next commands enable native matching. Existing MongoDB integration tests still require their separately documented opt-in setup. See `VERIFICATION.md` for checks actually completed on the hosted workspace.

Next research work remains a prospectively frozen independent evaluation, controlled input noise, and workload-sensitive planner evaluation against external document-design systems. A development win or loss should guide those experiments without becoming a universal superiority claim.
