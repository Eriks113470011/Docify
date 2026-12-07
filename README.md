# Docify

**Reviewed data imports into MongoDB, with reproducible schema-matching and database experiments.**

Docify is a local FastAPI application for profiling CSV, Excel and JSON files, reviewing schemas and field mappings, validating records, comparing proposed changes with MongoDB, and explicitly approving imports. It also provides a research CLI for comparing frozen column matchers and measuring the effects of MongoDB document layouts. The current application version is **1.12.2**. Completed research results below remain tied to the frozen V1.10 implementation.

[Quick start](#quick-start) · [Application guide](docs/USER_GUIDE.md) · [Benchmark results](docs/BENCHMARK_RESULTS.md) · [Reproduction guides](#reproducing-the-experiments) · [Verification](VERIFICATION.md)

## What Docify does

- **Profile and review:** inspect inferred types, edit target schemas, map or skip fields, and choose conversion rules before importing.
- **Assemble documents:** use flat imports or direct exact-key relationships to build one-to-one objects and one-to-many arrays, with conflict review and source lineage.
- **Compare before writing:** inspect new, changed and unchanged records, destination validation rules, and unique-index conflicts before approving MongoDB changes.
- **Reuse and audit:** save versioned pipelines, review file/column changes in later batches, search previews, and retain local import history and rejection reports.
- **Evaluate alternatives:** compare rule, lexical, semantic and measurement-enhanced matchers, and run separate controlled import and physical-layout experiments.

The web application defaults to **rule-based suggestions**. Optional enhanced matching uses an existing, checksum-validated frozen TF-IDF or measurement model with an explicit target schema and separate reference examples. Learned proposals always require confirmation. The application can measure indexed-record and grouped-array layouts on explicitly approved temporary collections, then select the fastest measured eligible design for a declared workload. Review the selected preview before approving destination writes. A separate advisor still accepts supplied costs. The historical physical-layout benchmark retains its separate shared rule planner.

## Quick start

Use **Python 3.11 or newer**. From the repository root:

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -e .
python3 -m docify.cli serve
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000). The interactive API reference is at [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs). On Windows, activate the environment with `.venv\Scripts\activate`.

Upload your own files to use previews, saved pipelines, and import history without MongoDB. Demo controls have been removed from the application; historical example endpoints require the explicit development-only `DOCIFY_ENABLE_DEMOS=1` setting. To enable database comparison and imports, add your working connection settings to a local `.env`:

```text
MONGODB_URI=your-working-connection-uri
DOCIFY_DATABASE=docify_demo
DOCIFY_COLLECTION=students
```

Keep existing working settings when upgrading. `.env.example` is a template. Normal startup reads `.env` while respecting existing exported variables; `python3 -m docify.cli serve --env-file .env` explicitly loads the file over exported settings. Connection credentials stay on the server and should not be committed.

For an optional local application database, run `docker compose up -d` and use `mongodb://127.0.0.1:27017`. The separate benchmark service uses port **27018**; it is described below.

## Review and import workflow

1. Upload your files and optionally supply a target schema. Choose enhanced matching only when a compatible model is configured and you can supply target reference examples.
2. Review schemas, mappings or explicit skips, conversion rules, and any relationships. Select one record-key field or a composite identity such as `ticker` + `date`.
3. Validate documents and resolve or explicitly reject merge conflicts.
4. Optionally **Measure & select fastest** for your read/update workload (the default) or database import stage. It compares eligible groupings automatically, applies the winner, selects a compatible collection and runs destination checks. Review the updated batch and destination, then click **Approve & import optimized batch**.
5. For a workflow without optimization, select the destination, **Compare with MongoDB**, review its checks and explicitly approve the import.
6. Inspect **Import history** and download any known rejection details. Compare again before retrying.

Reviewed imports preserve unrelated destination fields, conditionally update changed records, and skip unchanged business data. They do not delete main records absent from a batch. Relationship arrays represent the configured snapshot, so review removals as well as additions. Saved pipelines support reviewed reuse on later files and retain previous versions.

See the [application guide](docs/USER_GUIDE.md) for reviewed pipeline reuse, enhanced matching, preview search, portable pipeline files, schema and unique-index checks, API endpoints, local persistence, and partial or uncertain outcomes.

## Application upgrades in V1.12

- **1.12.2 complete optimization:** automatic grouping search under one consistent workload, automatic compatible destination selection, updated previews/checks, and one final **Approve & import optimized batch** action. Existing incompatible collections remain intact.
- **1.12.1 identity recovery:** Measure revisits the full original upload when a grouping field was mistakenly used as a unique key. It proposes a consistent date/identifier combination, rebuilds every valid row, and then times layouts. It cannot silently benchmark only the surviving rows. Genuine same-identity conflicts remain blocking for measurement.
- Composite record identities, persisted in saved flat and relationship workflows. For stock quotes, ticker + date identifies each observation; the generated regression case has 506 quotes.
- Actual application layout measurements, result-equivalence checks, growth limits, automatic selection into a reviewable preview, and downloadable evidence. Existing destination collections are not migrated automatically.
- Grouped-record upserts preserve earlier rows outside a partial upload. An identical replay performs zero document writes; changing one quote updates one corresponding storage document.
- Shared application-lifetime MongoDB connection pools and visible validation, connection, comparison, uniqueness-check and write timings.

See the [V1.12 usage, measurement scope and acceptance guide](UPGRADE-v1.12.md). Earlier V1.11 features remain available:

### V1.11 foundation

- A file-first workspace with runtime version labels and no demo buttons.
- Batched native uniqueness checks across the entire review, with bounded destination queries and 500-record browser write chunks. Cross-chunk duplicates remain blocking. The existing 30-second check, 14 MiB command and 64 MiB full-image budgets still apply; a larger record allowance does not guarantee every document shape fits those budgets.
- Visible comparison/import stages, elapsed time, chunk counts, readable outcomes, and read-only MongoDB reachability checks. Unknown write outcomes are never automatically retried; earlier acknowledged counts are retained.
- Visible mapping evidence and alternatives. Optional frozen model proposals remain unapproved and retain model/reference identities in the audit and import history.
- An optional layout comparison using your supplied equivalent-operation costs, document-growth bounds and separate storage figures. Missing evidence prevents a recommendation; it never migrates a collection or applies indexes.

To use an existing enhanced model, add a compatible local JSON model path to `.env`, then restart:

```text
DOCIFY_MATCHING_MODEL=model-runs/wdc-v18-measurements-001/tfidf-measurements/model.json
```

Models are not bundled or retrained on startup. Under **Matching options**, select enhanced matching, upload a separate target reference file, and supply a target schema whose columns agree with that reference. Reference records are not imported. The base application needs no ML training libraries for portable inference. See [V1.11 upgrade and acceptance guide](UPGRADE-v1.11.md).

## Final benchmark results

The final V1.10 experiments are complete. Settings were frozen after development and evaluated on separate synthetic domain families: **bookings, invoices and shipments**. Both holdout summaries match their previously frozen plans; three fresh-process trials per method retained identical predictions. Timing repetitions do not multiply the number of accuracy cases.

Across **48 relatedness holdout tasks**, the matching-stage results were:

| Matcher | Overall F1 | Median matching time, all 48 tasks | Median worker peak memory |
| --- | ---: | ---: | ---: |
| Valentine COMA with values | 86.44% | 0.507 s | 314.81 MiB |
| Docify TF-IDF | 85.00% | 0.200 s | 49.88 MiB |
| Docify TF-IDF + measurements | 88.31% | 0.219 s | 51.61 MiB |

The measurement-enhanced model improved F1 over COMA by **1.87 percentage points**, produced **15.63% fewer false proposals** (54 versus 64), used **56.77% less matching time**, and used **83.61% less Python worker peak memory**. All three methods recovered all 204 true correspondences. COMA won the unionable scenario; the measurement-enhanced model won both join scenarios, and view-unionable F1 was tied. Plain TF-IDF was faster but had lower overall F1 than COMA.

In the separate **45-task nested-JSON import holdout** at 100, 1,000 and 10,000 rows, all three methods required **zero corrections across 360 mapping decisions** and produced correct automatic and reviewed database states. Unchanged reimports attempted zero writes. Complete reviewed machine-processing medians were **130.778 s for COMA, 129.715 s for TF-IDF, and 130.816 s for measurement TF-IDF**: matching-stage gains did not become a substantial complete-import speed advantage.

A controlled **development** comparison on 15 original import tasks at 1,000 rows reduced complete machine-processing time by **73.77–75.48%** when equivalent uniqueness checks were batched. That shared workflow improvement benefits every matcher, including COMA. In the measured V1.10 release, batching was opt-in through `--unique-check-mode batched`. V1.11 now enables batched checks in the browser, supports up to 25,000 planned writes within existing resource budgets, and reports bounded write progress. This product integration does not rerun or change the published measurements.

These are synthetic, Valentine-inspired tasks, not a reproduction of the published Valentine corpus or proof of superiority over all Valentine algorithms. Nested data uses the same adapter for every matcher, and the import tasks use supplied schemas. The results do not establish arbitrary schema discovery, semantic row identity, or automatic dataset consolidation. Timing is descriptive; three repetitions do not establish statistical significance. Worker memory excludes MongoDB server memory.

See [Benchmark results and definitions](docs/BENCHMARK_RESULTS.md) for scenario tables, raw timing ranges, development/holdout separation, input checksums, and the exact measurement scopes.

## Reproducing the experiments

For the final matching and import comparisons, install the optional tooling:

```bash
python3 -m pip install -e '.[dev,benchmarks,external]'
python3 -m docify.cli --help
docker compose -f compose.benchmark.yaml up -d --wait
```

The benchmark MongoDB service is pinned to **7.0.48**, binds to loopback port **27018**, and uses generated owned namespaces. Keep Docker Desktop running for MongoDB experiments. The matching-only relatedness experiment does not need MongoDB. Native resources, downloaded datasets, trained models, and raw run outputs are not bundled; each guide explains how to prepare them.

| Experiment | Main commands | Detailed guide |
| --- | --- | --- |
| Final relatedness scenarios and nested imports | `prepare-final-benchmark`, `benchmark-relatedness`, `benchmark-imports`, `compare-import-runs` | [V1.10](UPGRADE-v1.10.md) |
| Matchers through the same reviewed import pipeline | `prepare-import-comparison`, `benchmark-imports`, `propose-import` | [V1.9](UPGRADE-v1.9.md) |
| Measurement features and matched lexical controls | `train-measurements-wdc`, `benchmark-external` | [V1.8](UPGRADE-v1.8.md) |
| External Valentine matchers and saved-error analysis | `prepare-external`, `benchmark-external`, `analyze-external` | [V1.7](UPGRADE-v1.7.md) |
| Typed CSV, indexing, references and embedding layouts | `prepare-workload`, `plan-database`, `benchmark-database`, `database-suite` | [V1.6.1](UPGRADE-v1.6.1.md) |
| Repeated WDC matching and saved-run diagnostics | `benchmark-suite`, `analyze-benchmark` | [V1.5](UPGRADE-v1.5.md) |
| Frozen MiniLM features and logistic heads | `prepare-encoder`, `train-semantic-wdc` | [V1.4](UPGRADE-v1.4.md) |
| TF-IDF matching and explicit WDC labels | `prepare-wdc`, `train-text-wdc`, `evaluate-wdc` | [V1.3](UPGRADE-v1.3.md), [V1.2](UPGRADE-v1.2.md) |

Use `.[models]` when fitting classifiers and `.[semantic]` for the pinned local encoder. These are optional extras, not requirements for the base web application. On Apple Silicon, the DistributionBased baseline may need native CBC; its verified `--cbc` setup is documented in [V1.7](UPGRADE-v1.7.md).

For exact reproduction of sealed V1.10 protocols, use the evaluated source commit `7e9fcf27263ef8a6026470a7289752f95aa4d66a` in a separate checkout; the application upgrades deliberately change the implementation identity. Always use a new output directory for a new attempt. Existing completed reports are never overwritten. Previously used holdouts remain evaluated evidence: a new model or policy needs newly reserved data. The upgrade guides retain the original chronological commands; [BENCHMARK_RESULTS.md](docs/BENCHMARK_RESULTS.md) records the completed evaluation status.

## Tests and verification

```bash
python3 -m pip install -e '.[dev]'
python3 -m pytest -q
for path in docify/static/*.js; do node --check "$path" || exit; done
```

Node.js is needed only for the JavaScript checks. Native MongoDB, Valentine, and encoder integrations are opt-in; an ordinary test run reports the unavailable integrations as skipped. [VERIFICATION.md](VERIFICATION.md) records the actual test environments, completed native checks, package validation, and historical results.

## Operating limits

Docify is a local development application, with no user accounts. It binds to `127.0.0.1`; do not expose it publicly. Run one server worker per state directory. By default, saved pipeline versions and import history live in `docify_state/pipelines.sqlite3` and `docify_state/history.sqlite3`; use `DOCIFY_STATE_DIR` for a fixed location and back it up when needed.

The web workflow is bounded: 10 files, 10 MiB per file, 25 MiB per session, and 25,000 source records. Upload sessions and approvals expire. Imports are not multi-document transactions and can have partial or uncertain outcomes. Exact-key relationships do not perform fuzzy entity resolution, chained joins, or automatic cross-collection consolidation. See the [application guide](docs/USER_GUIDE.md#conversion-rules-and-limits) for conversion, retention and resource limits.
