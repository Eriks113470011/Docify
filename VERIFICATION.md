# Verification for Docify 1.2.0

Based on V1.1 review commit `a0700ca4f24f3dfa464917139f8520c22a63e994` in `Eriks113470011/Docify`, PR #8. All 130 locally tracked baseline files matched the V1.1 GitHub tree by Git blob hash. Five additional legacy remote files are preserved by the remote base-tree overlay. V1.1 remains unmerged; V1.2 is a separate stacked review branch.

| Check | Result |
| --- | --- |
| Full Python suite with both optional learners | 397 passed |
| New WDC adapter/experiment tests | 38 passed |
| Opt-in native MongoDB tests | 8 skipped; no dedicated URI supplied |
| JavaScript syntax | All nine scripts passed |
| Existing DOM-contract harness against local APIs | Passed; no MongoDB deployment writes |
| Uploaded WDC ZIP | Original bytes preserved; 359 CSV files, 178 table pairs across three splits |
| Train/development annotations | 1,055/322 explicit labels; test labels not parsed for fitting/selection |
| Real fits and portable parity | Both passed; maximum absolute error below 1e-9 |
| Exact cross-split byte audit | Two test source tables duplicate training sources |
| Test evaluation | Explicit exclusions leave 87 pairs and 1,239 labeled correspondences |
| Frozen subset labeled-pair F1 | Logistic 0.659; boosted trees 0.665; best rule controls 0.616 |
| Wheel metadata | Version 1.2.0 and optional models extra |
| Wheel application source/assets | All 55 match tested source bytes |
| Extracted-wheel inference | Six-method WDC development evaluation passed with training imports blocked |
| Whitespace check | Passed |

## Archive and annotation checks

The uploaded archive SHA-256 is `e3c5f4c4313ac7c000f9c6531383a6d21e56658378c2698f5ff757688feda7e7`. Preparation retains the original ZIP, creates a pinned manifest and audits split membership/table byte overlap. It performs no path extraction and hashes rather than parses test labels. Empty notebook-checkpoint directories in this ZIP are accepted; their files would not be imported.

Tests reject traversal/absolute/backslash paths, unexpected files, links, duplicate entries, malformed ZIPs, compressed/expanded budget violations, manifest path/hash/member/version changes, duplicate cases and missing splits. Table/annotation checks cover ragged or malformed CSV, header-only tables, duplicate annotations, wrong indices/headers, invalid labels, unknown tables, missing table labels and malformed label-column names. Positional identities preserve duplicate column names and multiple positive sources for a target. The adapter does not assert that supplied labels are semantically correct; they remain benchmark annotations requiring appropriate research scrutiny.

Synthetic fixtures verify that unlisted pairs are absent from loss/metric denominators, unknown positive proposals are counted separately, and no complete source-unmapped accuracy or conversion/type ground truth is fabricated. The real subset contains 1,169 unknown column pairs in addition to its 1,239 explicit labels. Pair decisions do not enforce a one-to-one mapping.

## Training, freeze and evaluation

Actual scikit-learn 1.8.0 fits use only explicitly labeled train pairs, fixed V1.1 hyperparameters, balanced candidate-class weights and seed 42. Thresholds select development labeled-pair F1 on a fixed 21-point grid; both selected 0.60 before test labels were parsed. The logistic maximum fitted/exported probability difference was approximately 2.22e-16; boosted trees approximately 1.11e-16. Code, input/model hashes, dependency versions, trial metrics and timing are recorded in local reports.

The initial frozen model definition checksums were:

| Model | SHA-256 |
| --- | --- |
| Logistic | `38e775911bd9b051c9651d0bd5cc8491e5b2aec6b96a85217b4fc605de341959` |
| Boosted trees | `14dd95809f251e8aa0db80063a4f96ee8c3d51114d1b919816bc6a91b064aff9` |

Tests show that changed/unparseable test labels leave train-fit parameters and development-selected thresholds unchanged. Input changes during fitting and model changes during evaluation prevent publication. Cross-role table-byte overlap blocks preparation/fitting for development. Test overlap blocks evaluation before label parsing unless an explicit exclusion policy is supplied. Exclusions retain original split files and report official/evaluated populations separately. Earlier run directories are never overwritten.

The real archive has 71 train, 18 development and 89 test pairs. Two differently named test source tables match train bytes exactly. Excluding these two retains 87 pairs, 205 positive labels and 1,034 negative labels. Under the adapted independent-pair protocol, logistic finds 113 labeled true positives with 25 false positives; boosted trees find 115 with 26 false positives. These measurements are preliminary and do not establish statistical significance, broad generalization or equivalence to published benchmark scoring protocols.

## Application and packaging

The existing Python suite remains green. The DOM harness retains search/pages after 100, filtered downloads, full-batch scope, stale-response guards, schema/unique gates, pipeline restoration/transfer and safe text rendering. Only interface version labels changed; no rendered-browser visual walkthrough was performed.

The wheel contains all 55 application modules/assets with bytes matching tested source. A fresh process imports only the extracted wheel outside the source tree and evaluates all six methods on the 18-pair/322-label WDC development split while blocking sklearn/numpy/pickle/joblib imports. An invalid MongoDB URI remains unused. Pair artifacts use a separate strict JSON format, with bounded parameters/trees, checksums and a feature implementation hash; the V1.1 complete-mapping loader rejects them.

## Limits and work not performed

No raw WDC tables, archive, trained model weights or run outputs are committed. Only code, synthetic test fixtures and aggregate verification results are published. No Atlas deployment writes or native integration-suite runs were performed. The user's earlier NASDAQ/Atlas observations remain separate development-pilot evidence, documented in V1.1; they are not reinterpreted as WDC conversion or database-workload evidence.

Exact table hashes and pair IDs detect a subset of leakage, not semantic derivatives or complete source-family independence. Partial labels limit the meaning of precision/recall; unlisted proposals remain unknown. Independent pair classification differs from global one-to-one matching, complete source mapping and real human review-time measurement. No row-conversion accuracy, type-label accuracy, NLP model, production-model integration or database schema/index optimization is measured or implemented here.

Model commands remain synchronous and in memory without worker timeouts. RSS includes imports/all cases/methods over the process lifetime; prediction timing excludes parsing/profiling/metrics. These figures are not incremental per-method memory or database throughput. Final filesystem failures can leave an incomplete new output directory. Hashes do not authenticate model/label authorship. Two upstream deprecation warnings remain: AnyIO/pytest CallSpec2 and Starlette/HTTPX.

See `UPGRADE-v1.2.md` for the exact local commands, exclusion identities, complete result table and research protocol.
