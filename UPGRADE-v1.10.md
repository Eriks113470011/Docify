# Docify 1.10: final benchmark adjustments

**Completed evaluation status (December 6, 2026):** the Mac development and reserved family-transfer runs described here have now completed. See [final measured results](docs/BENCHMARK_RESULTS.md). Commands below retain the original preparation/freeze sequence for reproduction with new output paths; previously evaluated holdouts must not be presented as unseen after further tuning.

This release extends the development benchmark, not the claims attached to earlier results. It retains the original frozen TF–IDF and measurement models and the pinned Valentine COMA-with-values baseline. No model retraining was part of implementing this upgrade; the subsequent completed Mac holdout evaluation is documented separately.

## What the four Valentine scenarios mean

The definitions follow Section III of [Valentine (ICDE 2021)](https://arxiv.org/pdf/2010.07386). They describe relationships between datasets, not four additional models.

| Scenario | Constructed task | What this benchmark evaluates |
| --- | --- | --- |
| Unionable | Same conceptual columns, all columns correspond; disjoint records | Recovery and ranking of the complete shared schema |
| View-unionable | A shared subset plus an unmatched column on each side; disjoint records | Correct correspondences with explicit negative distractors |
| Joinable | Complementary columns, one common key, 50% overlapping key instances | Identification of the joining column |
| Semantically-joinable | The same logical key overlap with different string encodings and zero exact key overlap | Identification of the corresponding key columns despite representation changes |

These are new synthetic fixtures inspired by the paper, not a reproduction of Valentine's published corpus. Unionability can allow overlapping records; this bounded extension chooses zero overlap for unionable/view-unionable. The semantic scenario is a controlled format-equivalence test, not a comprehensive synonym/knowledge-base entity-resolution benchmark.

Each scenario is crossed with flat CSV versus nested JSON and clean versus perturbed target headers. Three development domain families and three separate holdout families give 48 cases per split, 96 total. Correspondence labels cover the complete candidate matrix. Scores, precision, recall, F1, native returned-list recall@1/@3 and recall at the size of the gold correspondence set are reported by scenario and all scenario/representation/noise cells. Discovery uses many-to-many native proposals; the import experiment retains its separate one-to-one resolver. Join scenarios interleave shared and unique entities so the fixed prefix sample retains overlap; both methods receive the same prefix.

Nested JSON is presented to both matchers through the same adapter: scalar object leaves retain their dotted paths; arrays remain atomic canonical JSON cells; both see identical first-N rows and 160-character clipping. Arrays are never exploded into unrelated rows. Adapter time is separate from matching time, and cold-worker time includes setup and audits. In this comparison COMA and frozen Docify models receive the same information.

**Scope of the photograph's suggestion:** Docify supports reviewing supplied schema mappings, parsing nested JSON and preserving validated nested values through MongoDB imports. This release demonstrates those behaviors. It does not establish automatic discovery of arbitrary nested schemas, semantic entity identity, arbitrary array alignment, or automatic consolidation of related datasets. The four-scenario experiment discovers column correspondences; it does not execute semantic row joins. The new import fixtures are view-unionable import tasks, not four types of automatic MongoDB merge.

## Import phase profiling and equivalent batching

`benchmark-imports` now records comparison, destination validation, uniqueness validation, journal, and guarded importer times. A second breakdown inside guarded import separates comparison recheck, destination-rule recheck, uniqueness recheck, destination setup, write preparation and acknowledged bulk writes. The nested breakdown overlaps its parent and must not be added twice. The HTML and `database-stages.csv` show these costs.

`--unique-check-mode row-wise` retains the original application check. `--unique-check-mode batched` groups up to 50 unchanged MongoDB conflict predicates per round trip with a leading `$match` followed by bounded `$facet` branches. MongoDB still decides scalar, null/missing, sparse-index, array-hit and numeric equality. Incoming duplicates, all-destination index-creation checks, final metadata/data/conflict rechecks, write guards, validators, journaling and no-write replay remain active. MongoDB resource/command limits still block unavailable checks. The application/browser default remains row-wise until explicitly changed in a separately validated product update; the optimization is opt-in for this final experiment.

This improvement is applied identically to COMA and both Docify models. Improvements in shared database processing are not attributed to a particular matcher.

## Install and preserve existing results

```bash
python3 -m pip install -e '.[dev,benchmarks,external]'
python3 -m docify.cli --help
docker compose -f compose.benchmark.yaml up -d --wait
```

Keep Docker Desktop running. Use new output names for every attempt; interrupted runs are not final reports. Do not delete existing benchmark volumes or application data. Existing V1.9 corpora and model files are compatible.

## Prepare the final additional inputs

```bash
python3 -m docify.cli prepare-final-benchmark \
  --size 100 --size 1000 --size 10000 \
  --rows 100 --seed 42 \
  --output benchmark-runs/final-v110-source-001
```

`relatedness/manifest.json` has 96 matching cases (48 development, 48 reserved). `nested-imports/manifest.json` has 90 import cases (45 development, 45 reserved). Preparation creates and hashes truth but does not evaluate it. `--rows` controls the matching fixture size; `--size` controls full import volume. With `--sample-rows 20`, increasing import volume does not increase the matcher's sample window.

## Run the four scenarios on development only

```bash
ORT_DISABLE_TELEMETRY=1 python3 -m docify.cli benchmark-relatedness \
  --manifest benchmark-runs/final-v110-source-001/relatedness/manifest.json \
  --resources model-runs/valentine-resources-001 \
  --model model-runs/wdc-v13-tfidf-002/model.json \
  --model model-runs/wdc-v18-measurements-001/tfidf-measurements/model.json \
  --sample-rows 20 --trials 3 --worker-timeout 7200 \
  --output benchmark-runs/final-v110-relatedness-development-001
```

No MongoDB connection or writes occur in this matching-only experiment. `summary.json` retains every candidate score and the repeated costs. `report.html` and `results.csv` separate the four scenarios and their representation/noise cells. Native missing COMA proposals remain absent, not synthetic zero-score proposals. Header noise changes actual header strings; target aliases are derived only from those same visible strings.

## Bounded before/after development pilot on the original corpus

Use the existing V1.9 corpus so the import optimization is isolated. This loop runs three trials of all three methods at 1,000 rows in each mode. Use the same source checkout, Docker settings and model files for both runs. Do not edit application source during either run.

```bash
for docify_check_mode in row-wise batched; do
  ORT_DISABLE_TELEMETRY=1 python3 -m docify.cli benchmark-imports \
    --manifest benchmark-runs/import-v19-source-001/manifest.json \
    --resources model-runs/valentine-resources-001 \
    --method valentine-coma-values \
    --model model-runs/wdc-v13-tfidf-002/model.json \
    --model model-runs/wdc-v18-measurements-001/tfidf-measurements/model.json \
    --size 1000 --trials 3 --backend mongodb \
    --unique-check-mode "$docify_check_mode" --worker-timeout 7200 \
    --confirm-benchmark-writes \
    --output "benchmark-runs/final-v110-import-1000-$docify_check_mode-001" || break
done
```

```bash
python3 -m docify.cli compare-import-runs \
  --baseline-run benchmark-runs/final-v110-import-1000-row-wise-001 \
  --candidate-run benchmark-runs/final-v110-import-1000-batched-001 \
  --output benchmark-runs/final-v110-import-1000-comparison-001
```

Comparison rejects changed code/models/inputs/pipeline settings, changed correctness, changed predictions, and failed no-write replays. Also inspect the recorded host and server metadata: physical host identity and Docker resource allocation are not automatically established by a plan hash. The original Mac V1.9 scaling report remains a historical reference; it cannot be passed off as a controlled before/after run from a different implementation. If the pilot passes, repeat both modes at `--size 100 --size 1000 --size 10000` with new output directories and compare them. Report median reductions and raw ranges; three repetitions do not establish statistical significance.

## Run actual nested imports with the selected mode

First change the size/trial settings to a bounded pilot if desired; then use the full matrix below after correctness checks pass.

```bash
ORT_DISABLE_TELEMETRY=1 python3 -m docify.cli benchmark-imports \
  --manifest benchmark-runs/final-v110-source-001/nested-imports/manifest.json \
  --resources model-runs/valentine-resources-001 \
  --method valentine-coma-values \
  --model model-runs/wdc-v13-tfidf-002/model.json \
  --model model-runs/wdc-v18-measurements-001/tfidf-measurements/model.json \
  --size 100 --size 1000 --size 10000 \
  --trials 3 --backend mongodb --unique-check-mode batched \
  --worker-timeout 7200 --confirm-benchmark-writes \
  --output benchmark-runs/final-v110-nested-development-001
```

Scalar input fields have nested source paths. Output documents preserve arrays containing objects with nested `details`, item order, empty/null arrays, and converted numeric items. Missing required arrays and invalid item values have explicit rejection truth. Existing unmapped destination fields are preserved, unchanged replay writes nothing, and all final business values are checked. Review corrections are simulated oracle edits, not measured human time.

## Freeze before the one-use reserved evaluations

Make all model/policy/code decisions from development first. Freezing rejects changed development inputs or code. Both freeze commands hash holdout artifacts without parsing their annotations. Do not run a holdout, inspect its errors, tune a model and call the same cases unseen again.

```bash
python3 -m docify.cli freeze-relatedness \
  --manifest benchmark-runs/final-v110-source-001/relatedness/manifest.json \
  --development-run benchmark-runs/final-v110-relatedness-development-001 \
  --trials 3 --output benchmark-runs/final-v110-relatedness-frozen-001

python3 -m docify.cli freeze-import-comparison \
  --manifest benchmark-runs/final-v110-source-001/nested-imports/manifest.json \
  --development-run benchmark-runs/final-v110-nested-development-001 \
  --trials 3 --backend mongodb \
  --output benchmark-runs/final-v110-nested-frozen-001
```

To release holdout later, repeat the corresponding benchmark command with `--split holdout`, the matching frozen `--protocol .../protocol.json`, identical models/window/trial/backend/mode settings, and a new output directory. The claim marker is single-use, including after a failed evaluation. No holdout was evaluated while implementing this release. The subsequent frozen Mac evaluations are now complete; see the final results linked above.

## Reporting the contributions

1. Keep the original WDC result and original synthetic import scaling result as separately scoped evidence.
2. Add the four-scenario results with all losses and ties, not only the best row. A useful quality comparison can differ from the earlier 100% synthetic ceiling.
3. Add before/after shared workflow times and phase breakdowns. A faster MongoDB check benefits all matcher substitutions.
4. Add nested import correctness, rejected-invalid-row accuracy, mapping corrections, machine times and worker memory. Final database correctness after oracle review is a shared invariant, not an automatic matching win.
5. Add the one-use source-family holdout only after final freezing. These generated scenarios remain synthetic; broader claims still require independently reviewed real inputs.

Background: [Valentine source](https://github.com/delftdata/valentine), [MongoDB 7.0 `$facet` semantics and limits](https://www.mongodb.com/docs/v7.0/reference/operator/aggregation/facet/).
