# Real-data testing and model work after V1.0

V1.0 supplies a repeatable offline measurement path. The bundled synthetic smoke corpus is a regression check. It does not establish real-data accuracy, Atlas compatibility or a trained model. Keep the current hybrid matcher as the fixed production baseline while gathering evidence.

## 1. Curate and freeze independent real sources

Choose independent datasets from at least three domains. Record origin, license/access terms, download date, transformation history and any random sampling seed/method. Preserve source identifiers, unfamiliar headers, missing fields, conflicting types, false-friend names, nested values and schema drift. Label expected mappings, intended column types, complete accepted documents, rejections and duplicates independently of Docify's predictions.

Divide original source families into train, development and final test sets before sampling or generating perturbations. Keep related files and derivatives in one group/split. Pin source/schema/label hashes in the manifest and independently check labels. Random samples are saved inputs, not regenerated differently for each method. The evaluator checks groups and identical bytes; near-duplicate/semantic leakage still needs human review.

Use the V1.0 command and report format described in [UPGRADE-v1.0.md](UPGRADE-v1.0.md). Run the train/development splits to discover failures; do not repeatedly inspect final-test errors while tuning. Keep private corpora and outputs outside Git.

## 2. Verify real MongoDB behavior separately

Use a dedicated development URI for the existing opt-in tests:

```bash
DOCIFY_TEST_MONGODB_URI='mongodb://127.0.0.1:27017' python3 -m pytest tests/test_mongo_integration.py tests/test_comparison_integration.py tests/test_history_integration.py tests/test_preflight_integration.py tests/test_unique_integration.py -q
```

These tests create/drop fresh `docify_test_<random id>` databases and require MongoDB 6.0+ for native checks. Do not point them at a production deployment. In the interface, import a reviewed real-data batch into a separate development destination, query expected IDs/types/relationships, repeat it to confirm unchanged counts, and test corrected values, destination validator failures and unique-key conflicts. Save comparison and import reports, including partial/uncertain outcomes. Offline accuracy results do not verify database writes.

## 3. Compare models against frozen baselines

The project task is field mapping/schema inference, with human review before conversion and import. V1.1 provides offline logistic-regression and gradient-boosted-tree training/comparison tools described in `UPGRADE-v1.1.md`. No final architecture is selected and no real-data-trained weights are bundled. The synthetic demo is an engineering check, not paper evidence. The NASDAQ pilot is a previously inspected development baseline from one source family.

First compare normalized exact names, fuzzy names, names/aliases and the existing hybrid on the same real corpus. Publish counts for mapped/unmapped accuracy, high-confidence precision/coverage, corrections, type inference, silent conversion errors and safe rejections. Separate unfamiliar schemas and source families in error analysis.

The V1.0 candidate export provides supervised source/target pairs with name similarity, token overlap, type compatibility and value-pattern evidence. A mapped source has one positive candidate; an explicitly unmapped source has all negative candidates. V1.1 trains both classical learners on those signals directly from pinned manifests, tunes the recommendation threshold on development sources, and reports frozen predictions alongside all four rule controls. It measures conversion using each method's own predicted mappings separately from oracle-mapped conversion. Type inference needs its own labeled task/features and evaluation rather than reusing mapping labels as if they were type labels.

Train only from train examples. Preserve source groups in any internal cross-validation. Record seeds, feature definitions, model/library versions, training time and artifact hashes. Evaluate a frozen model on final test sources once choices are fixed. Compare latency, process memory and correction burden alongside accuracy. An optional language model should come after the deterministic baseline is credible, with its own cost/latency and error analysis.

## 4. Keep the review boundary

V1.2 adds a mapping-only WDC T2D-SM-WH experiment. Supplied labels cover sampled column pairs; unlisted pairs remain unknown, and multiple positive proposals per column are retained. The adapter measures pair classification/ranking, not complete source-mapping accuracy or row conversion. Two byte-identical train/test sources in the supplied archive require explicit reported test exclusions. Record both the official population and the resulting 87-pair subset, and disclose that this adapted protocol differs from global one-to-one matching baselines. See `UPGRADE-v1.2.md` for the frozen seed-42 run and its limitations. Near-duplicate/source-family independence still needs curator review.

A model proposes mappings/types and explains evidence. It does not confirm mappings, resolve identities, change validators, authorize writes or bypass comparison. Preserve rejection reports and human corrections as separately reviewed labels; do not automatically treat every past suggestion or successful database write as correct training truth.

V1.3 adds train-only lexical TF-IDF matching, a combined text/rule classifier and a header-only input ablation on the same WDC pair protocol. Full text/combined models share fitted vocabulary and IDF; the header-only variant retrains its representation and classifier. The first comparison improves F1 over the frozen classical baseline while increasing false positives and inspection volume. It does not establish that combining signals is universally better or that lexical similarity provides pretrained semantic understanding. See `UPGRADE-v1.3.md` for the fixed configurations, scores, sampling and allocation/timing definitions.

A later semantic embedding/transformer experiment should use train/development evidence for all choices, document any pretrained corpus overlap risk and obtain independent final evidence; the current public test scores have already been inspected. Keep compute/memory costs and review burden visible. Schema-design and index advisors need a separate workload benchmark: measure query latency, write cost, storage and correctness for explicit design alternatives before claiming database efficiency improvements. More model families are useful when they test a hypothesis, rather than simply increasing the model count.

Persistent review plans, resumable jobs, streaming, shared deployment access control, PDF/OCR and broader joins remain separate future work. V1.1 requires explicitly invoked offline commands; it does not silently train from successful imports or change the production matcher.
