# V1.0: reproducible evaluation before model training

V1.0 adds an offline evaluation command alongside the existing local interface. It compares field-mapping baselines, checks type inference against labels, validates complete converted business documents, exports labeled candidate features, and records input/code hashes, environment, timing and worker peak RSS. It creates no MongoDB connection and changes no stored pipelines/history. Keep `.env` and the complete `docify_state/` directory.

## Install and check the interface

Stop the server. From your existing clone:

```bash
git fetch origin
git switch --track origin/codex/v1.0-evaluation
source .venv/bin/activate
python3 -m pip install -e '.[dev]'
python3 -m docify.cli serve --env-file .env
```

If the branch already exists locally, use `git switch codex/v1.0-evaluation`. On Windows activate `.venv\Scripts\activate`. Refresh the browser; it should display 1.0. Re-run the large preview demo and your saved pipeline workflow as before. Evaluation runs in a second terminal or with the server stopped.

## Run the bundled evaluation

```bash
python3 -m docify.cli evaluate --manifest evaluation/smoke/manifest.json --split smoke --output evaluation-runs/smoke-001
```

Choose a new output directory each time. The command refuses to overwrite an existing run. Open `evaluation-runs/smoke-001/report.md` for the readable report.

The three **synthetic** cases cover retail CSV, device JSONL with nested source fields, and workforce JSON with typed array values. There are 18 labeled fields and 16 labeled rows: six accepted, nine rejected and one exact duplicate. They include leading-zero IDs, a precision-losing number, a fractional integer, missing values, ambiguous dates with an explicit date order, conflicting repeated keys, dirty booleans and nested array conversion failures.

Expected smoke results: all 16 conversion outcomes/documents match and silent conversion errors are zero. Mapping methods can differ; the tiny cases contain deliberate aliases and are regression fixtures, not evidence that the hybrid method generalizes. Conservative type inference can disagree with a labeled domain type on a dirty column. That disagreement appears in its metric without changing conversions or labels.

| Output | Contents |
| --- | --- |
| `report.md` | Readable mapping/conversion comparison and per-case performance |
| `summary.json` | Numerators, denominators, versions, environment, pinned artifacts/code, timings, RSS and protocol |
| `field-results.jsonl` | One field/method result, predicted and expected target/type, score and review flag |
| `row-results.jsonl` | Parsed row/location, expected/actual outcome, error field/code pairs, mismatch paths; no business values |
| `candidate-examples.jsonl` | Every source/target candidate pair, four evidence features, binary label, source group/split/hash |

Outputs omit raw samples and complete business documents. Field names, expected mapping labels, source locations, relative artifact names and provenance can still be sensitive. Keep real private corpora and their reports local.

Exit status is **0** when all labeled conversion rows agree, **1** when conversion results disagree (reports are still written), and **2** for invalid/missing/changed input or a worker failure/timeout. Mapping/type mistakes are reported as metrics and do not make the command exit 1. A case has a 120-second default timeout; `--case-timeout 300` changes it, within 1–600 seconds. A failed/invalid run publishes no final directory; a final filesystem failure can leave an incomplete new directory.

## Add a real dataset case

Create a directory outside version control for your corpus. Store the source, a target schema in Docify's existing format, manually checked labels, and a manifest together. The complete examples under `evaluation/smoke/` are templates. CSV, TSV, XLSX, JSON, JSONL and NDJSON use the existing parsers; formula workbooks need a values-only export.

Each manifest case declares:

```json
{
  "id": "orders-provider-a",
  "source_group": "provider-a-original-export",
  "domain": "retail",
  "split": "train",
  "data_kind": "real",
  "provenance": "Record the source URL/provider, download date, license, sampling method and labeling reviewer here.",
  "sampling_seed": 11347,
  "source": {"path": "orders.csv", "sha256": "REPLACE_WITH_SHA256"},
  "schema_file": {"path": "schema.json", "sha256": "REPLACE_WITH_SHA256"},
  "labels": {"path": "labels.json", "sha256": "REPLACE_WITH_SHA256"}
}
```

Wrap case objects in `{"format":"docify.evaluation","format_version":1,"name":"My frozen corpus","cases":[...]}`. The hash placeholders must be replaced with lowercase SHA-256 digests. For any artifact:

```bash
python3 -c "import hashlib; from pathlib import Path; print(hashlib.sha256(Path('orders.csv').read_bytes()).hexdigest())"
```

The runner verifies every declared artifact before execution and again before publishing. Source, schema and labels must stay inside the manifest directory; absolute paths, `..` traversal and symlinks escaping it are rejected. It never opens a source URL. If a file changes, inspect and review the change before deliberately updating its hash. Hashes detect changes; they do not authenticate labels or establish independence.

Label **every parsed source field exactly once**, using its original header or flattened JSON path. A null target is an explicit skip. `inferred_type` is the independently expected source-column type (`string`, `integer`, `number`, `boolean`, `date`, `object`, `array`); omit it or use null when genuinely unknown, and it is excluded from that metric. Do not fill it from Docify's predictions when constructing ground truth.

Label **every parsed row exactly once**, with one-based parsed order. Blank skipped lines are not rows; XLSX order follows sheet order and each sheet's data rows. Outcomes are `accepted`, `rejected` or `duplicate`. Accepted labels require the complete expected business document, including expected omitted/present fields; exclude `__docify` metadata. Use JSON `12.0` when the expected converted type is number rather than integer, and Extended JSON dates such as `{"$date":"2026-10-01T00:00:00.000Z"}`. Rejected labels require expected `field`/`code` errors; duplicates require neither documents nor errors.

```json
{
  "fields": [
    {"source":"ID", "target":"record_id", "inferred_type":"string"},
    {"source":"qty", "target":"quantity", "inferred_type":"integer"}
  ],
  "rows": [
    {"row":1, "outcome":"accepted", "document":{"record_id":"001", "quantity":2}},
    {"row":2, "outcome":"rejected", "errors":[{"field":"quantity", "code":"conversion"}]}
  ]
}
```

The evaluator uses labeled mappings as an **offline oracle** to isolate conversion quality. These bindings do not approve a mapping in the interface or authorize an import. Mapping suggestions are measured independently; row accuracy is not an end-to-end automatic mapping score. This version evaluates individual flat source files, including their nested values/typed arrays, rather than multi-file joins or destination behavior. Existing merge/MongoDB tests remain separate.

## Freeze splits before experiments

| Split | Purpose |
| --- | --- |
| `smoke` | Small synthetic checks for the runner |
| `train` | Learn model parameters from labeled candidate features |
| `development` | Choose thresholds, features and hyperparameters |
| `test` | Frozen sources used for final evaluation after choices are fixed |

Assign split membership by **original source family**, before random sampling or adding header/value perturbations. Every sample, renamed export and noisy derivative of a source must retain the same `source_group` and split. The runner rejects groups or byte-identical sources crossing any splits. It cannot infer that two differently encoded files came from the same original source; the curator must record that relationship. Do not split candidate rows or source rows randomly across train/test.

For reproducible random samples, save the sampled file, record the seed and selection method, and pin its bytes. `sampling_seed` records provenance; the evaluator does not perform sampling. Curate multiple independent sources across at least three domains; include unfamiliar aliases, unrelated lookalike names, schema drift, missing/dirty values and identifier preservation. Do not use the smoke fixtures for training claims.

Run each real split separately, using new output directories:

```bash
python3 -m docify.cli evaluate --manifest /absolute/path/to/corpus/manifest.json --split train --output evaluation-runs/train-001
python3 -m docify.cli evaluate --manifest /absolute/path/to/corpus/manifest.json --split development --output evaluation-runs/dev-001
```

Leave the test split unused while choosing a model and thresholds. Train only from the train export; development and test exports carry labels for their own evaluation, not training. See [RESEARCH.md](RESEARCH.md) for the real-data/database/model sequence.

## Metric and performance definitions

Four fixed methods use the same target schema, parsed profiles and labels: `exact` compares normalized target names; `name` uses name-only fuzzy matching without aliases; `aliases` adds target and built-in aliases to name evidence; `hybrid` uses the existing name/token/type/value-pattern method. All use the current 0.55 suggestion cutoff, deterministic schema-order ties, and the same review policy (score 0.86, margin 0.12, type compatibility 0.7, profile warnings and target collisions). Baseline ranking omits the ablated evidence; shared review flags still use compatibility/warnings. Scores are not calibrated probabilities. The production default remains hybrid.

Mapping accuracy includes correct explicit skips. Mapped/unmapped accuracies expose each subset. High-confidence precision is correct, mapped, non-review suggestions divided by all mapped, non-review suggestions. Coverage is all mapped, non-review suggestions divided by all fields. Corrections needed counts wrong target/skip decisions, not observed human editing time. Type inference compares labeled column types and excludes unknown labels. All ratios retain numerator/denominator; empty denominators yield null, not a fabricated zero or perfect score. Aggregates are micro averages across fields/rows.

Conversion compares outcome, exact JSON types and complete accepted documents, with ordered arrays and explicit date values. Rejection diagnostics compare sets of field/code pairs. Silent conversion errors count accepted rows with incorrect documents plus accepted rows labeled rejected/duplicate. Unexpected rejections and total row mismatches are reported separately. These metrics rely on ground-truth quality; independently review labels.

Each case runs in a fresh subprocess. Timing separates parsing, profiling, each mapping method and oracle conversion. Pipeline throughput includes all four methods; it is not the UI's single-method import throughput. Worker peak RSS includes interpreter/imports, labels and evaluation output construction; it is not incremental Python allocation, and is null on unsupported platforms. Parent memory, database/network performance, worker startup and output serialization are outside that pipeline metric. Repeat representative small/medium/large cases on the same environment before making performance claims.

Existing parser limits apply: 10 MiB/source, 25,000 parsed records/file, 500 fields. Additional evaluation limits: 100 cases/manifest, 2 MiB manifest/schema, 20 MiB labels, 25,000 candidate pairs/case, 100,000 records and 10,000 source fields per run. Separate runs can cover a larger corpus. This is an offline in-memory evaluator, not streaming ingestion.
