# Final benchmark results — Docify 1.10.0

Completed and audited on December 6, 2026. This records supplied Mac measurements, separately from the earlier hosted Linux validation in [VERIFICATION.md](../VERIFICATION.md). The final model, threshold and input policies were fixed before the reserved domain-family evaluations. No holdout findings were used to tune the evaluated implementation.

## Experiment design and audit

- Matching: 48 synthetic holdout table-pair tasks, comprising four relatedness scenarios × flat/nested representations × clean/noisy target headers × three reserved domain families. Each table has 100 generated rows; every matcher receives the same first 20 rows and 160-character cell limit. Arrays are atomic canonical JSON cells, not exploded rows. There are 2,040 labeled candidate pairs, including 204 true correspondences.
- Imports: 45 synthetic nested-JSON holdout tasks at 100, 1,000 and 10,000 source rows; five input variants and three reserved domain families. All methods use the same supplied target schema, one-to-one resolver, preview, validation and guarded MongoDB importer. The selected uniqueness mode is `batched`, with a 500-record import batch size.
- Reserved families: bookings, invoices and shipments; development families remain separate. The fixtures share a generator, so this is synthetic family transfer, not independently sourced real-world evaluation.
- Both experiments use COMA with values, the original frozen TF-IDF model (threshold 0.75), and the frozen measurement-enhanced model (threshold 0.80). COMA retains native returned proposals. Matching discovery is many-to-many; the import resolver is a separate policy.
- Each method has three cold-process trials. All expected cases and repetitions are present, each trial refers to its frozen plan hash, and outcome hashes agree within each method. All matching confusion matrices were recomputed from the supplied candidate predictions. Shared-view hashes agree across methods and trials.
- All 810 nested database-arm state checks passed, all 810 replay checks attempted zero writes, and every generated import namespace reported owned-collection cleanup. These are repeated checks across 45 unique tasks, three methods, three trials and two arms, not 810 independent accuracy tasks.
- Host: Apple M3, 16 GiB RAM, macOS ARM64, Python 3.14.4. MongoDB server: 7.0.48. Recorded host metadata matches development. Worker memory is Python RSS, not whole-system or MongoDB server memory.

## Matching holdout

F1, precision and recall below pool the labeled candidate pairs (micro-aggregation); repetitions do not multiply accuracy denominators.

| Matcher | Precision | Recall | F1 | True proposals | False proposals | Missed true pairs |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Valentine COMA with values | 76.12% | 100.00% | 86.44% | 204 | 64 | 0 |
| Docify TF-IDF | 73.91% | 100.00% | 85.00% | 204 | 72 | 0 |
| Docify TF-IDF + measurements | 79.07% | 100.00% | 88.31% | 204 | 54 | 0 |

| Scenario | COMA F1 | TF-IDF F1 | TF-IDF + measurements F1 |
| --- | ---: | ---: | ---: |
| unionable | 100.00% | 85.71% | 87.80% |
| view-unionable | 92.31% | 92.31% | 92.31% |
| joinable | 48.00% | 66.67% | 80.00% |
| semantically-joinable | 48.00% | 66.67% | 80.00% |

The measurement-enhanced model improves overall F1 by 1.87 percentage points versus COMA, with 15.63% fewer false proposals (54 versus 64) and the same 204 true correspondences. Both join categories improve from 48.00% to 80.00% F1. All methods already rank the correct joining column pair first: join-category recall at the size of the ground-truth set is 100%. This demonstrates fewer additional proposals at the frozen operating points, not an entity-resolution or join-ranking breakthrough. COMA wins unionable F1, view-unionable F1 ties, and the original TF-IDF model has lower overall F1 than COMA.

All methods have identical flat and nested aggregate quality within each method. Noisy headers do not uniformly lower F1 on these constructed fixtures. Neither result supports a general claim about native nested understanding or arbitrary noise robustness. Semantically-joinable cases test controlled key-format equivalence at the column level; no semantic row join is executed.

| Matcher | Matching seconds, median [min–max] | Cold worker wall seconds, median | Worker peak MiB, median |
| --- | ---: | ---: | ---: |
| Valentine COMA with values | 0.507432 [0.485882–0.526324] | 5.070372 | 314.81 |
| Docify TF-IDF | 0.200031 [0.198631–0.202072] | 1.701332 | 49.88 |
| Docify TF-IDF + measurements | 0.219346 [0.218537–0.219671] | 1.721627 | 51.61 |

Matching time covers all 48 tasks and excludes model setup, the common adapter, truth auditing and process startup. The common adapter takes approximately 1.06–1.09 seconds per whole trial and remains outside the matching-time percentage. Cold worker time includes setup, adaptation, scoring and audits. Compared with COMA, measurement TF-IDF uses 56.77% less matching time and 83.61% less worker memory; original TF-IDF uses 60.58% less matching time and 84.16% less worker memory.

Development and holdout are reported separately:

| Matcher | Development overall F1 | Holdout overall F1 |
| --- | ---: | ---: |
| Valentine COMA with values | 85.71% | 86.44% |
| Docify TF-IDF | 85.00% | 85.00% |
| Docify TF-IDF + measurements | 88.31% | 88.31% |

The improvement over COMA is 2.60 points on development and 1.87 points on holdout. Earlier WDC development evidence remains separate: COMA had higher F1 than the measurement model there (0.7826 versus 0.7478). The new synthetic holdout does not reverse or replace that real-data observation.

## Nested import holdout

Every method has 0/360 mapping corrections, 45/45 exact mapping cases, 45/45 correct automatic database states and 45/45 correct reviewed database states. All automatic row decisions match truth; unsafe acceptances and incorrect accepted documents are zero. Input variants include clean, renamed, abbreviated, role-confusion and dirty-value records. The checks include ordered nested object arrays, empty/null arrays, missing required arrays, invalid nested items, preserved destination values, journal completeness and unchanged replay.

| Matcher | Complete reviewed machine seconds, median [min–max] | Worker peak MiB, median |
| --- | ---: | ---: |
| Valentine COMA with values | 130.777817 [127.418557–132.511284] | 657.03 |
| Docify TF-IDF | 129.715477 [127.393778–130.279326] | 427.16 |
| Docify TF-IDF + measurements | 130.816258 [128.116649–137.656303] | 428.66 |

| Source rows per task | COMA seconds | TF-IDF seconds | TF-IDF + measurements seconds |
| --- | ---: | ---: | ---: |
| 100 | 1.785859 | 1.650201 | 1.641576 |
| 1000 | 11.917385 | 11.489556 | 11.659435 |
| 10000 | 117.074573 | 116.631086 | 117.520330 |

Each size row is a median of the entire 15-task size group, not a per-record latency. Whole-run medians and the sum of per-size medians need not coincide. Complete reviewed machine time includes parsing, profiling, matching/resolution, reviewed preview, application comparison, destination and uniqueness checks, journaling and acknowledged import writes. It excludes human review, benchmark database seeding, truth auditing and the separate replay. The separately named automatic-machine time stops at unassisted preview and should not be described as complete database-import time.

Import times have overlapping observed ranges. The measurement model is 0.03% slower than COMA by the complete-pipeline median; original TF-IDF is 0.81% faster. These results do not establish a substantial full-import speed advantage. Measurement TF-IDF uses 34.76% less workflow-worker memory than COMA; this has a different boundary from matching-only RSS and excludes MongoDB server memory. Review corrections are simulated oracle edits, not measured human time saved.

## Shared uniqueness optimization — development only

The controlled before/after experiment used the original 15 import tasks at 1,000 rows, three trials per method in each mode. Source, models, inputs, policies, recorded host metadata and MongoDB versions matched; only uniqueness-query grouping changed. Prediction/outcome audits, both database arms and no-write replays were preserved.

| Matcher | Row-wise seconds | Batched seconds | Reduction |
| --- | ---: | ---: | ---: |
| Valentine COMA with values | 32.272660 | 7.914048 | 75.48% |
| Docify TF-IDF | 29.142663 | 7.625544 | 73.83% |
| Docify TF-IDF + measurements | 28.837643 | 7.562795 | 73.77% |

These are complete 15-task reviewed-machine medians. For original TF-IDF, initial uniqueness validation fell from 12.171 to 1.791 seconds and the mandatory pre-write uniqueness recheck fell from 12.368 to 2.084 seconds. Neither check was removed. The reduction is a shared Docify workflow optimization that also benefits COMA, not a matcher-specific database advantage. This controlled before/after result is only for 1,000-row development tasks; no row-wise-versus-batched holdout or full three-size before/after campaign is claimed. These measurements describe V1.10. The separate V1.11 product update enables batched browser checks; it does not alter or rerun these frozen results.

## Measurement glossary and scope

- **Precision:** true proposed correspondences divided by all proposed correspondences; higher means fewer wrong proposals among the suggestions.
- **Recall:** true proposed correspondences divided by all labeled true correspondences; higher means fewer missed matches.
- **F1:** `2 × precision × recall / (precision + recall)`. It balances the two measures rather than counting abundant negative pairs as successes.
- **Percentage points:** subtraction of percentages; 88.31% minus 86.44% is a 1.87-point gain.
- **Time or memory reduction:** `100 × (1 − candidate / baseline)`. This differs from a speedup multiplier or a relative F1 increase.
- **Median and range:** the middle of three recorded costs and their observed minimum/maximum. Three timing repeats do not create independent datasets or establish statistical significance.
- **Correct automatic import:** inferred mappings and row decisions produce the expected database facts before oracle review. Reviewed correctness alone is a shared workflow invariant.

The results compare a specific COMA-with-values configuration exposed through Valentine, not the entire Valentine framework or every included algorithm. Both systems receive the same flattened matching view. Supplied schemas and validated nested imports do not establish arbitrary nested-schema inference, semantic entity resolution, or automatic consolidation. Physical-layout results remain a separate experiment with a shared rule planner. Broader claims require independently reviewed real inputs.

## Evidence identities

The uploaded reports retain raw candidate predictions, trial-level case details, timing samples and database/replay audit outcomes. Raw outputs and model artifacts remain outside Git; retain the completed run directories with the prepared data and frozen protocols. The published compact metrics below make the README figures traceable without publishing business records or large reports.

| Evidence | SHA-256 |
| --- | --- |
| Matching holdout summary (uploaded summary(5).json) | `eee158657d64995d5b8fb4115e66648bbc85c04be68bb616daaee123895e8780` |
| Nested import holdout summary (uploaded summary(4).json) | `991a8533f48e9eb8438d7b87f54b73cfdc871fd7b43f3c60330af5afd0ab41f8` |
| Matching frozen protocol | `e5f94573a1dd96ca195bc9118edae1da0c694f01cec2def818128a32b0ce73ee` |
| Nested frozen protocol | `97ffeeb7feb32baa374c00342ffed1705bc02195c5d8630d8c6d7c45c77ea1af` |
| Matching holdout plan | `ce6bda3f9bf3bf9438fb11ebe7ee2a7730323ad250b886f5ccd1b9d30107b87d` |
| Nested holdout plan | `d65afbafe0f937fe8682cef461569911a607d99a0e248079496585986081c613` |

[Reproduction commands and original protocol design](../UPGRADE-v1.10.md) · [Current README](../README.md) · [Compact metrics](benchmark-results-v1.10.json)
