# V1.9 — compare the complete reviewed import workflow

This milestone turns the Valentine comparison into a practical import experiment. It compares matcher substitutions inside **the same Docify workflow**, not two standalone importing products. The development run can guide improvements; a separately frozen evaluation checks the resulting configuration. There is no assumption that Docify must win every metric.

The four default configurations are:

| Configuration | Matching evidence | Selection |
| --- | --- | --- |
| `docify-hybrid` | Existing application hybrid with its fixed scoring rules | Top proposal above 0.55, then deterministic collision abstention |
| `docify-profile` | Existing hybrid plus bounded column-format evidence and conversion feasibility | Same collision policy; fixed refinement threshold 0.70 |
| `valentine-coma-values` | Pinned Valentine COMA with schema and values, existing native selection settings | Best returned proposal, then the same collision abstention |
| `valentine-coma-values-profile` | **The same profile refinement applied to COMA's returned candidates** | Same refinement threshold and collision policy |

Both adapters get the same first 20 rows and 160-character cells from the source and a separately supplied target reference table. Destination schemas have no alias hints in this first comparison. Source/target column orders are shuffled. The import task requires one source per target; the previous WDC discovery benchmark still allows multiple correspondences.

## Update

```bash
git fetch origin
git switch codex/v1.9-import-comparison
git pull --ff-only origin codex/v1.9-import-comparison
source .venv/bin/activate
python3 -m pip install -e '.[dev,models,external]'
```

Reuse `model-runs/valentine-resources-001`. If it has not been prepared:

```bash
python3 -m docify.cli prepare-external \
  --output model-runs/valentine-resources-001
```

COMA does not require CBC. The existing native-CBC option remains available in the separate V1.7 distribution-based benchmark.

## Prepare 100, 1,000 and 10,000 source rows

```bash
python3 -m docify.cli prepare-import-comparison \
  --size 100 --size 1000 --size 10000 --seed 42 \
  --output benchmark-runs/import-v19-source-001
```

There are 15 development tasks per size: three domain families, each with clean, renamed, abbreviated, misleading-role-header and dirty-value variants. Invalid numbers/dates, missing keys, exact duplicates, existing-record updates, unchanged records and an untouched existing record have explicit truth. The manifest also contains 15 **synthetic evaluation tasks per size**, grouped into different domain families. No benchmark has run simply because the files exist. These generated families share a template; they are not independent real-world evidence or the published Valentine dataset.

The application accepts at most 25,000 parsed records per upload; this first suite permits 10–10,000 rows per task. The older 100,000-enrollment database-layout benchmark remains a different experiment.

## Start with an offline pilot

```bash
ORT_DISABLE_TELEMETRY=1 python3 -m docify.cli benchmark-imports \
  --manifest benchmark-runs/import-v19-source-001/manifest.json \
  --resources model-runs/valentine-resources-001 \
  --size 100 --trials 1 --backend offline \
  --output benchmark-runs/import-v19-offline-pilot-001
open benchmark-runs/import-v19-offline-pilot-001/report.html
```

Offline results verify parsing, matching, corrections, conversion and **projected** final business state. They do not measure MongoDB writes. Every output directory is new; increment the suffix after an interrupted or completed attempt.

## Run the actual MongoDB workflow

Use the dedicated benchmark server from V1.6.1:

```bash
docker compose -f compose.benchmark.yaml up -d
```

If that server is already running on port 27018, reuse it. The default connection is `mongodb://127.0.0.1:27018/?directConnection=true`. For another dedicated loopback instance, set `DOCIFY_BENCHMARK_URI`. This benchmark never reads `MONGODB_URI` or `.env`, selects an existing application database, or targets Atlas.

Pilot first:

```bash
ORT_DISABLE_TELEMETRY=1 python3 -m docify.cli benchmark-imports \
  --manifest benchmark-runs/import-v19-source-001/manifest.json \
  --resources model-runs/valentine-resources-001 \
  --size 100 --trials 1 --backend mongodb \
  --confirm-benchmark-writes \
  --output benchmark-runs/import-v19-mongo-pilot-001
open benchmark-runs/import-v19-mongo-pilot-001/report.html
```

Then run all three sizes:

```bash
ORT_DISABLE_TELEMETRY=1 python3 -m docify.cli benchmark-imports \
  --manifest benchmark-runs/import-v19-source-001/manifest.json \
  --resources model-runs/valentine-resources-001 \
  --trials 3 --backend mongodb --worker-timeout 7200 \
  --confirm-benchmark-writes \
  --output benchmark-runs/import-v19-development-001
open benchmark-runs/import-v19-development-001/report.html
```

The terminal reports **input sizes**, case counts and trial numbers. Each cold worker runs all selected development cases. A 100-row pilot therefore does not run 1,000 or 10,000 rows; the full command above does.

Each method/trial uses fresh random `docify_bench_import_*` namespaces with ownership tokens. Both automatic and oracle-reviewed arms start with identical existing records and validators/indexes. The benchmark calls the actual `compare_preview`, destination preflight, unique-index check and `import_comparison` functions in chunks of at most 500 planned documents. It checks the full resulting business state, preserves existing unmapped fields, replays the same import and requires zero additional writes. Both methods log their acknowledged operations through the application's SQLite history functions in **benchmark-local** worker journals. Owned collections are removed after each case. A killed worker's log records its generated namespace for inspection; no unrelated database is a cleanup target.

## Include the existing frozen models

Repeat `--model` on either benchmark command, for example:

```bash
ORT_DISABLE_TELEMETRY=1 python3 -m docify.cli benchmark-imports \
  --manifest benchmark-runs/import-v19-source-001/manifest.json \
  --resources model-runs/valentine-resources-001 \
  --model model-runs/wdc-v13-tfidf-002/model.json \
  --model model-runs/wdc-v18-measurements-001/tfidf-measurements/model.json \
  --size 100 --trials 1 --backend offline \
  --output benchmark-runs/import-v19-model-pilot-001
```

This interface accepts portable WDC logistic/boosting, lexical and measurement models. Measurement models require the stored sample window (20 in the previous run). Semantic models remain available in `benchmark-external`; this initial import comparison does not reimplement their warm encoder sessions. No retraining is required. These are mapping methods, not trained physical database designers.

For a direct repeated comparison of the existing learned matchers with COMA through actual imports, use:

```bash
ORT_DISABLE_TELEMETRY=1 python3 -m docify.cli benchmark-imports \
  --manifest benchmark-runs/import-v19-source-001/manifest.json \
  --resources model-runs/valentine-resources-001 \
  --method valentine-coma-values \
  --model model-runs/wdc-v13-tfidf-002/model.json \
  --model model-runs/wdc-v18-measurements-001/tfidf-measurements/model.json \
  --size 100 --trials 3 --backend mongodb \
  --confirm-benchmark-writes \
  --output benchmark-runs/import-v19-model-comparison-001
```

This bounded model comparison uses all 15 development variants at the selected size. Remove `--size 100` to run all prepared sizes. Keep the four-configuration rule/refinement run as an ablation; an improvement over the old rule matcher is not automatically an improvement over the best frozen learned matcher.

## Interpret the reports

- `report.html` and `results.csv`: raw scores, correction counts, percentage differences from COMA, and per-size machine times.
- `summary.json`: all trial details, grouped errors, per-variant outcomes, timing distributions, memory boundaries and exact database-state checks.
- `workers/*/response.json`: proposals, ranks, reasons, formatting/conversion diagnostics and bounded error examples.
- `workers/*/journal/history.sqlite3`: actual benchmark-local application journal when MongoDB was used.
- `plan.json`, `settings.json`, `run-state.json`: pinned input/model/resource/package/source identities, deterministic randomized trial order and completion state.

**Unassisted results are retained.** Invalid or incorrect automatic mappings count as errors; they are not excluded. The oracle-reviewed arm changes every incorrect mapping using explicit labels and then validates/imports the result. Its correctness establishes the shared workflow's behavior, not automatic model accuracy. Corrections count assignments, replacements and explicit skips. All fields are inspected; these counts are not user clicks, review seconds or demonstrated time saved.

F1 uses complete field correspondence truth in this task. Recall@1/@3 use returned candidates and include every positively labeled source field. Matching-plus-selection times measure both the native scorer and any refinement; worker wall times additionally include startup and audits. Reviewed machine time includes parsing/profiling, matching, resolution, corrected preview and, for MongoDB, actual comparison/check/journal/write work. It excludes human review, oracle auditing and benchmark seeding. Peak worker RSS includes the full Python workflow but excludes MongoDB server memory. Do not mix these memory numbers with V1.8 matching-only results.

The original COMA native settings remain a declared fixed baseline, not a development-tuned upper bound. `docify-profile` uses a fixed 35% native-score / 65% formatting-histogram overlap, excludes candidates with fewer than 80% convertible nonempty sampled values, and accepts refined scores at 0.70. It does not convert units, understand arbitrary semantic roles, calibrate probabilities, or know the oracle labels. Similar formatting can belong to unrelated columns, so review is required.

## Use the improvement in an actual reviewed application task

```bash
python3 -m docify.cli propose-import your-input.csv \
  --schema your-schema.json --reference independent-reference.csv \
  --method docify-profile \
  --output output/profile-import-proposal-001
```

This produces `suggestions.json` and an **unapproved** `review-plan.json`. Review every mapping, set `confirmed=true` for approved mapped fields and `reviewed=true` for the plan, then use the existing converter:

```bash
python3 -m docify.cli preview your-input.csv \
  --plan output/profile-import-proposal-001/review-plan.json \
  --output output/profile-import-preview-001
```

`propose-import` also accepts the other three declared methods, including COMA with prepared `--resources`. It never writes MongoDB. This is an opt-in CLI workflow; the browser application's default suggestion path remains unchanged.

## Freeze before final evaluation

Inspect development results, implement justified changes, rerun **all** compared development configurations, and stop changing code/policies. Then freeze the completed run:

```bash
python3 -m docify.cli freeze-import-comparison \
  --manifest benchmark-runs/import-v19-source-001/manifest.json \
  --development-run benchmark-runs/import-v19-development-001 \
  --trials 3 --output benchmark-runs/import-v19-frozen-001
```

Only after freezing, run the separate evaluation families with exactly the same model options, backend, sample window, sizes and trial count as the frozen plan:

```bash
ORT_DISABLE_TELEMETRY=1 python3 -m docify.cli benchmark-imports \
  --manifest benchmark-runs/import-v19-source-001/manifest.json \
  --resources model-runs/valentine-resources-001 \
  --split holdout --trials 3 --backend mongodb --worker-timeout 7200 \
  --protocol benchmark-runs/import-v19-frozen-001/protocol.json \
  --confirm-benchmark-writes \
  --output benchmark-runs/import-v19-evaluation-001
```

The protocol includes the exact implementation, model files, resources and input hashes. An evaluation claim is one-use even if interrupted; inspect infrastructure failures before arranging another explicitly documented evaluation. Hashes detect mutation, not label authenticity. Do not tune to these results and call a subsequent run an untouched holdout.

## Supply independently labeled real tasks

The same manifest format accepts `data_kind: "real"` or `"mixed"` and a reviewed provenance description. Each case supplies six hashed relative artifacts: source CSV/XLSX/JSON, an independent reference table, a `TargetSchema`, complete field/row labels in the existing evaluation format, initial business documents, and the complete expected final business documents. Dates use Extended JSON. Every source field needs a target or explicit skip; every parsed row needs an accepted document, rejection with field/code reasons, or duplicate outcome. Every domain/source family and repeated source/reference byte identity stays in a single split. Target reference columns must exactly cover the destination schema. Aliases are omitted in this comparison for parity.

Use actual independently reviewed labels; never infer them from the matcher being evaluated or turn unannotated pairs into negatives. New independent domain families are more informative than more seeds from these same six-column templates.

## Validation

```bash
python3 -m pytest tests/test_import_comparison.py -q
DOCIFY_TEST_EXTERNAL_RESOURCES="$PWD/model-runs/valentine-resources-001" \
  python3 -m pytest tests/test_import_comparison.py -q
DOCIFY_TEST_EXTERNAL_RESOURCES="$PWD/model-runs/valentine-resources-001" \
DOCIFY_TEST_IMPORT_MONGODB=1 \
  python3 -m pytest tests/test_import_comparison.py -q
```

The MongoDB opt-in needs the same dedicated loopback benchmark server. `VERIFICATION.md` records only checks and development measurements actually completed. The project evaluation holdout is intentionally not consumed during implementation.
