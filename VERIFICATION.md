# Verification for Docify 1.0.0

Based on merged V0.9 main commit `64be81255d2bbbf85c8b4900a3a52b0cc2524f4b` in `Eriks113470011/Docify`. All 99 relevant local baseline files matched the merged GitHub tree's Git blob hashes before implementation. Existing tracked Finder/state files were preserved.

| Check | Result |
| --- | --- |
| Python suite | 316 passed |
| Opt-in live MongoDB tests | 8 skipped; no dedicated test URI supplied |
| JavaScript syntax | All nine application scripts passed `node --check` |
| Frontend DOM-contract harness against running local APIs | Passed; no MongoDB deployment writes |
| New synthetic evaluation smoke corpus | Three domains/formats, 18 labeled fields, 16 labeled rows |
| Smoke conversion results | 16/16 expected outcomes/documents; zero silent conversion errors |
| Candidate feature export | 92 labeled source/target pairs, including explicit unmapped fields |
| Repeated run content | Field, row and candidate JSONL outputs byte-identical; timing/RSS intentionally variable |
| Default hybrid behavior | Student-demo suggestions exactly equal to captured V0.9 suggestions |
| Wheel build | Passed; metadata version 1.0.0 |
| Wheel application modules/assets | All 49 match tested source byte-for-byte |
| Wheel-only CLI evaluation | Passed from extracted wheel outside source tree; invalid MongoDB URI unused |
| Git whitespace check | Passed |

## Offline evaluator acceptance

The actual source parsers, profile inference, four matching methods and conversion engine run against independently handwritten synthetic expected labels. Cases include retained leading-zero keys, fractional integer/precision-loss rejection, explicit ambiguous-date interpretation, required values, duplicate/conflicting keys, flattened nested inputs, booleans and typed-array conversion. Separate tests exercise CSV, TSV, JSON, JSONL and XLSX through the evaluator.

All source fields and parsed rows must have unique, complete labels. Invalid target bindings, missing/duplicate labels, malformed versions, duplicate/nonfinite/deep JSON, path/symlink escapes, oversized artifacts and changed hashes are rejected. Source groups or identical bytes crossing splits are rejected. Separate train/development/test runs export only the selected cases. Input changes during a run invalidate publication; earlier output directories remain unchanged. Invalid-label CLI runs exit 2 without publishing; deliberate wrong document/outcome labels exit 1 with mismatch reports. Timeout cleanup is checked.

Metric tests verify wrong high-confidence suggestions, type errors, correction counts and explicit null results for empty denominators. Complete document comparisons distinguish boolean/integer/number types, leading-zero strings, extra/missing fields, ordered arrays and date values. Wrong accepted documents and unsafe acceptances are counted separately. Reports contain mismatch paths and diagnostic codes rather than raw business values. The smoke cases' private-note strings do not appear in evaluator outputs. Candidate exports cover every target, retain source group/split/hash, and have one positive per mapped source or all negatives for an explicit skip.

Each case runs in a fresh Python worker. Reports include input and implementation hashes, dependency/runtime versions, stage timing and lifetime process peak RSS. RSS includes the interpreter, imports, labels and evaluation state; the pipeline throughput metric covers parsing/profiling/four methods/oracle conversion. These definitions do not imply representative production performance. Repeated outputs preserve deterministic decisions and examples; timings and memory depend on the environment.

## Existing application and packaging

The default hybrid's student-demo output was captured before refactoring and compared exactly afterwards. Existing Python tests and the DOM-contract harness retain preview search/pages after 100, filtered exports, full-batch import scope, stale-response guards, safe text rendering, schema/unique gates, history and pipeline version/restore/transfer behavior. Only interface version labels changed; a rendered-browser/visual walkthrough was not performed.

The 1.0.0 wheel contains all 49 tested application modules/assets, including the new evaluator. A separate process imports only the extracted wheel, executes the full three-case evaluation with an invalid MongoDB URI present, and produces 16/16 conversion matches and 92 candidate examples. The corpus/templates and research/upgrade documents are repository files; an installed wheel accepts an explicitly supplied local corpus manifest.

## Limits and work not performed

No real external dataset was collected or labeled, no model was trained, and no research accuracy claim is made. The synthetic smoke corpus deliberately contains aliases and cannot establish generalization. Offline conversion uses labeled oracle mappings and evaluates individual source files, not automatic end-to-end mapping, multi-file join quality, destination compatibility or database throughput. `RESEARCH.md` defines the next real-data/database/model sequence.

All eight native MongoDB tests were skipped. No user Atlas deployment was written. Contract doubles and an unused invalid URI do not prove native server semantics, connectivity or permissions. MongoDB adapters, preflight behavior and persisted-state formats are unchanged.

Existing parser limits apply; evaluation additionally bounds manifest/case/label sizes, candidate pairs and aggregate rows/fields. Sources and derived variants still need correct curator-supplied groups; the runner cannot detect semantic leakage between differently encoded sources. Sampling seeds are recorded, not applied. Hashes detect changes but do not authenticate ground truth. Evaluation and ingestion remain in memory; neither is a streaming or resumable job system. Final output filesystem errors can leave an incomplete newly created directory, while existing run directories are never overwritten.

Two upstream deprecation warnings remain: AnyIO/pytest CallSpec2 and Starlette/HTTPX. The retained legacy `scripts/evaluate.py` also runs; it remains a tiny synthetic regression aid.
