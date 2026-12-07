# Docify V1.11 — research findings in the application

V1.11 updates the working review/import workspace. Published V1.10 benchmark scores and timing distributions remain historical evidence; this release does not retrain those models, retune thresholds, rescore holdouts or claim a new measured speedup.

## Upgrade

Keep your working `.env`, local state directory, models and original inputs. Update to this branch/release, reinstall the package and restart the one local server:

```bash
source .venv/bin/activate
python3 -m pip install -e .
python3 -m docify.cli serve
```

Open `http://127.0.0.1:8000` and refresh the page to load the updated JavaScript. Both version labels come from `/api/health`; the application reports `1.11.0`. No database or pipeline migration is required. Existing destinations, validators, retained rules and history remain in place.

## Changes you will see

1. **Your files come first.** Demo buttons and milestone labels have been removed. Historical synthetic example endpoints are disabled by default and omitted from OpenAPI. Developers may explicitly set `DOCIFY_ENABLE_DEMOS=1` to run old fixture walkthroughs; test fixtures enable this only within their isolated environment.
2. **Whole-batch checks and bounded writes.** Browser comparisons use the existing batched native uniqueness engine. Incoming duplicates are grouped across the entire planned batch, including records in different write chunks. Destination predicates are grouped in sets of at most 50; approved browser writes use 500-record chunks and one durable overall history entry. The product review allowance is 25,000 planned writes, matching the existing source-record limit. The historical internal/CLI checker still defaults to its original policy unless explicitly configured.
3. **Clear progress and outcomes.** Comparison/import stages, elapsed seconds and write-chunk counts are visible. Complete, partial and uncertain outcomes have readable summaries; technical reports remain available. Earlier acknowledged counts survive a later failed write command. The application disables automatic driver write retries and does not retry an uncertain command itself. Compare current database state before another approval.
4. **Reachability is explicit.** **Check MongoDB** performs a read-only ping. A configured URI and a reachable server are distinct. Ping does not prove destination permissions or compatibility.
5. **Optional enhanced proposals.** Existing frozen portable TF-IDF and measurement models can propose browser mappings with a separate target reference file. Learned mappings and abstentions require explicit confirmation, including skipped fields; the API enforces this as well as the browser. Evidence/alternatives are visible rather than confined to a tooltip; manual target changes update or clear the displayed score.
6. **Optional layout comparison.** For a new collection, supply frequencies, equivalent-operation costs, projected document/relationship growth and optional storage estimates. The advisor compares supplied weighted costs and explains each operation's contribution. Missing evidence prevents a recommendation; ties remain ties. It never changes MongoDB, creates indexes or applies a design.

## Configure enhanced matching

Use an existing compatible, checksum-valid JSON model. For example, if the corresponding completed artifact exists locally, add this optional line to `.env`:

```text
DOCIFY_MATCHING_MODEL=model-runs/wdc-v18-measurements-001/tfidf-measurements/model.json
```

Alternatively point to the original frozen TF-IDF JSON model. Restart after changing configuration. Models are not bundled, downloaded or trained automatically. Inference uses the existing portable implementation and requires no scikit-learn, Valentine, Java or encoder installation. Corrupt, missing or incompatible models produce an explicit error; there is no silent replacement method.

Under **Matching options**, choose enhanced matching and supply:

- Source files to import.
- A Docify target schema using the existing field-specification format.
- A separate CSV/Excel/JSON reference file whose columns match that target schema exactly. Reference examples are never imported.

Matching uses up to the first 20 rows and 160 characters per cell, with at most 25,000 source/target candidate pairs across the session. The session retains the verified model and reference identity. Changing target column names requires compatible reference examples in a new upload session. The model does not authorize mappings or writes, convert physical units, infer arbitrary nested schemas or choose relationships. Merge assembly continues to use reviewed rules; saved pipelines retain reviewed mappings, not reference records or a fitted model.

## Limits and recovery

The source limits remain 10 files, 10 MiB/file, 25 MiB/session and 25,000 source records. Reference-file bytes count toward the session allowance. The existing 30-second check budget, 14 MiB commands, 64 MiB full-image reads and supported scalar-index rules still apply. In particular, native global duplicate grouping must fit its bounded command. Large or wide records may require smaller sessions. Exceeded or unsupported checks remain **unavailable**, never a fabricated pass, and known conflicts cannot be overridden.

Progress is process-local and requires the page/server to remain running. It is not resumable execution or streaming ingestion. Durable history records the overall import outcome; uncertain current-chunk counts are never inferred from previous acknowledged chunks. Recompare the same preview after a failure, or re-upload original sources if the session expired. Fresh checks and explicit approval are required for another attempt. Imports remain nontransactional and concurrent changes may still cause a partial result.

## Acceptance checks

Install the test extra and run the ordinary suite and JavaScript syntax checks:

```bash
python3 -m pip install -e '.[dev]'
python3 -m pytest -q
for path in docify/static/*.js; do node --check "$path" || exit; done
```

The new tests use fresh product fixtures independent of the completed holdouts. They cover disabled normal example routes, reachability/error privacy, fixed model/reference identities, unapproved learned proposals, whole-batch duplicates across distant chunks, mandatory conflict rechecks, uncertain-write counts, zero-write replays, and layout-cost/constraint decisions.

For live application checks, explicitly select an isolated local MongoDB test server. These tests create random `docify_test_...` databases and remove them afterward:

```bash
DOCIFY_TEST_MONGODB_URI='mongodb://127.0.0.1:27018/?directConnection=true' \
  python3 -m pytest -q tests/test_application_integration.py
```

They exercise complete 1,105- and 25,000-record browser-API imports, one overall history entry, zero-write replays, and cross-chunk duplicate rejection. Resource budgets still govern other document shapes and machines.

The optional real-browser script requires Playwright and a prepared Chromium installation:

```bash
python3 -m pip install playwright
python3 -m playwright install chromium
python3 tests/browser_acceptance.py --base-url http://127.0.0.1:8000
```

By default it exercises upload, manual review, preview, cost advice and mobile layout without database writes. `--enhanced` additionally exercises a configured compatible model. `--owned-database` permits live writes only when the exact server-configured destination is a disposable `docify_test_ui_<32 hex characters>` database with a `records` collection; never point this mode at application data. The development acceptance run additionally exercised native writes and unchanged replay in an owned namespace. [VERIFICATION.md](VERIFICATION.md) records the completed checks and actual integration skips.

## Research artifacts

The original matching feature implementations and historical school-layout selection rules remain unchanged. For exact sealed-protocol reproduction, use evaluated source commit `7e9fcf27263ef8a6026470a7289752f95aa4d66a` in a separate checkout. V1.11 has a new implementation identity. Existing holdouts remain evaluated evidence; a new matcher or policy needs newly reserved evaluation data before making new research claims.
