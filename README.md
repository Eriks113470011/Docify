# Docify

**A working first milestone for automatic, reviewable data ingestion into MongoDB.**

Docify reads unfamiliar CSV, Excel, and JSON files, profiles their values, suggests a shared schema and field mappings, and lets you review the result before exporting or importing. This implementation follows the initial scope in the supplied Docify proposal.

## Start locally

Requires Python 3.11 or newer. On macOS or Linux, open Terminal in this folder:

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -e '.[dev]'
python3 -m docify.cli serve
```

Open **http://127.0.0.1:8000**. The API documentation is at **http://127.0.0.1:8000/docs**. On Windows, activate the environment with `.venv\Scripts\activate` instead.

Click **Try the student demo**, confirm the uncertain mappings, check the schema approval box, and select **Validate documents**. Preview, JSON exports, and rejected-record reports work without a database. The source includes the example workbook; generating it again is optional.

The demonstration has 12 source records across CSV, JSON, and Excel. Its expected result is **5 accepted documents, 5 rejected records, and 2 exact duplicates**. The rejected records include an invalid boolean, a missing key, an invalid number, an out-of-range GPA, and a conflicting repeated student ID. IDs such as `00101` and postal codes such as `00501` remain strings.

## Enable MongoDB imports

With Docker installed, an optional local database can be started with:

```bash
docker compose up -d
```

Set these variables in the terminal that starts Docify, then restart the server:

```bash
export MONGODB_URI='mongodb://127.0.0.1:27017'
export DOCIFY_DATABASE='docify_demo'
export DOCIFY_COLLECTION='students'
python3 -m docify.cli serve
```

For MongoDB Atlas, use your connection URI instead. Keep the URI out of uploaded files, browser code, screenshots, and Git. Copy `.env.example` to `.env` beside `pyproject.toml` and put the settings there, or export them as shown above. **Docify automatically loads `.env` at server startup.** The exact key is `MONGODB_URI` (uppercase, with an underscore). Restart the server after editing the file.

The current working directory's `.env` takes priority over the source checkout's `.env`. Existing exported environment variables take priority over values in the file. If an old exported URI is overriding your file, run `unset MONGODB_URI` before starting Docify. Values are loaded without dollar-sign interpolation so credentials are preserved. The URI is never returned by the health endpoint.

The review screen displays the configured database and collection. After validating, explicitly approve the write and select **Import accepted documents**. Import uses `UpdateOne(..., upsert=True)`, a unique index on the chosen record key, and batches of 500. The database account needs permissions to write, create indexes, and, for a new collection, create a collection with a validator.

New collections receive the generated MongoDB validator. Existing collection validators are preserved. Existing data with duplicate or missing keys can prevent creation of the required unique index; Docify reports the failure without deleting or repairing existing records.

Imports are not one transaction: successful writes can remain after another batch or write fails. Per-record bulk write failures are reported. A connection or acknowledgement failure may leave an uncertain partial result; inspect the collection before retrying. Stable record keys make retries repeatable, while other unique indexes and concurrent writers can still cause conflicts.

### Troubleshoot an import

The **MongoDB configured** badge only confirms a nonempty URI is loaded; it does not test the connection. Docify first sends a read-only `ping` before starting an import. If that fails, the error explicitly states that this request attempted no document writes.

Version 0.1.2 reports the driver exception class and available numeric code, with guidance for authentication (code 18), permissions (13), duplicate keys (11000), index conflicts (85/86), collection validation (121), DNS, and TLS or network failures. The same safe diagnostic appears in Terminal. Raw driver messages, connection strings, hosts, and credentials are not echoed. Network guidance lists possible causes; it cannot prove whether Atlas IP access, a firewall, DNS, or cluster availability caused a timeout.

If Atlas rejects authentication, check the database user's credentials and URL encoding rather than the Atlas website login. If the server cannot be reached, check the project's Network Access list for this computer's current public IP and verify that the cluster is available. A successful ping does not prove collection write permissions. An error after the connection check retains the warning about potentially partial writes. Do not delete existing collections or disable TLS verification to troubleshoot.

## What this version implements

- CSV and TSV with UTF-8/BOM support, `.xlsx` workbooks with multiple sheets, JSON objects/arrays, JSON Lines, and NDJSON.
- Source filenames and row, sheet, or JSON record locations; original values are retained.
- Missing-value counts, distinct-value counts, samples, observed types, and conservative type inference.
- Schema inference and reusable user-supplied target schemas.
- Field matching based on names, known aliases, observed value patterns, and target-type compatibility.
- A local interface for editing the schema, choosing mappings, skipping fields, and confirming uncertain matches.
- Required fields, nullable fields, type checks, numeric bounds, allowed choices, and a unique record key.
- Native BSON dates, MongoDB Extended JSON date exports, rejected-record reports, source provenance, and transformation decisions.
- Duplicate detection within the reviewed input and batch upserts into MongoDB.
- A CLI, automated tests, an opt-in live database test, and a small labeled regression benchmark.

## Schema and conversion decisions

`examples/student-schema.json` is a complete target schema. Each field has a safe flat name and a type: `string`, `integer`, `number`, `boolean`, `date`, `object`, or `array`. Options include `required`, `nullable`, `aliases`, `minimum`, `maximum`, `choices`, and `date_format` (`iso`, `mdy`, or `dmy`). Set `reject_unmapped` to reject records with nonempty skipped source fields.

The configured `record_key` must name a required, non-nullable string or integer field. Inferred student schemas suggest `student_id`; other datasets may need a manually selected key. Composite keys are a later extension.

No source value is automatically treated as a null token other than actual nulls or blank/whitespace strings. Literal strings such as `NA`, `null`, and `unknown` remain data. Leading-zero numeric strings are protected from numeric conversion. Integer conversions reject decimals, booleans, and values outside BSON's signed 64-bit range. Decimal strings whose conversion to a Python float would visibly change their decimal representation are rejected. Exact financial decimals will need a future Decimal128 field type.

ISO dates are accepted when the agreed type is `date`. Dates such as `03/04/2026` require an explicitly selected `mdy` or `dmy` format. Naive dates and datetimes use UTC, and timezone-aware timestamps are normalized to UTC. Identifier values already stored numerically in Excel or JSON cannot have lost leading zeros reconstructed.

Nested JSON objects are flattened into source paths such as `student.id` for mapping. Target fields are flat in this milestone. Arrays and empty objects can remain values. Recursive target structures, array element validation, and suggestions to embed or reference documents are future work.

Optional missing values are omitted from transformed documents, so `$set` upserts do not erase existing fields. A required nullable field supplied as a blank value becomes null; an entirely absent required field is rejected. Every preview checks BSON encodability and reserves space below MongoDB's document limit for provenance.

Within one preview, identical normalized documents sharing a key are counted as duplicates and skipped. If the same key has conflicting normalized documents, the **first valid record wins** and the later record is rejected with its source location. File order and record order therefore matter. This version does not merge complementary records or ask a language model to resolve conflicts. Across separate imports, accepted fields for a matching key update the existing document.

Every stored document includes `__docify` metadata with source location, a source hash, the original record as JSON text, and conversion decisions. That metadata describes the latest imported source for that document; it is not a permanent revision history. Download the full audit to retain the complete per-run report.

## How matching works

For each source field and target field, Docify calculates:

```text
score = 0.60 × character similarity
      + 0.15 × token overlap
      + 0.15 × inferred type compatibility
      + 0.10 × observed value pattern compatibility
```

Exact normalized names and known/user-defined aliases receive direct name evidence: `0.80 + 0.10 × type compatibility + 0.10 × value pattern compatibility`. Value patterns currently recognize email, US postal code, boolean, and identifier-like samples, with type compatibility as the fallback. Up to four distinct values provide pattern evidence; they are not a guarantee about the entire column.

Candidates below 0.55 are left unmapped. A suggested match requires review if its score is below 0.86, its lead over the next candidate is below 0.12, its types conflict, its profile has warnings, or another source field targets the same destination. Mapping scores are heuristic scores, not calibrated probabilities. The user approves the schema and mappings before a preview can be generated. Many-to-one mappings within a dataset are blocked.

Known student aliases are deliberately included for the initial demonstration. Generalizing to other domains is part of the research work, not a claim already demonstrated by these examples.

## CLI workflow

```bash
python3 -m docify.cli analyze examples/students.csv examples/enrollment.json examples/updates.xlsx --schema examples/student-schema.json --output output/review
```

Inspect `profiles.json` and `suggestions.json`. Edit `review-plan.json`: review each mapping or explicitly skip it with `target: null`, set `confirmed: true` for mapped fields, and set `reviewed: true` after reviewing the target schema. Keep the same input files in the same order for preview:

```bash
python3 -m docify.cli preview examples/students.csv examples/enrollment.json examples/updates.xlsx --plan output/review/review-plan.json --output output/preview
```

The CLI produces documents, a full audit, rejected records, duplicates, and a MongoDB validator. It does not write to MongoDB. The local interface provides the explicitly confirmed import operation.

## Verification

```bash
python3 -m pytest -q
python3 scripts/evaluate.py
```

The benchmark compares hybrid matching with normalized exact-name matching and measures type inference on 12 manually labeled fields. It also reports elapsed time, traced Python memory, and values per second. These tiny regression fixtures overlap the implemented aliases and are **not a held-out evaluation or meaningful throughput benchmark**. Do not use their accuracy as a general research result. `DEVELOPMENT.md` describes the evaluation still needed.

The live integration test is skipped unless a separate test URI is provided:

```bash
DOCIFY_TEST_MONGODB_URI='mongodb://127.0.0.1:27017' python3 -m pytest tests/test_mongo_integration.py -q
```

That test creates a fresh database named `docify_test_<random id>`, verifies repeat imports and server validation, then drops only that test database. The ordinary test suite exercises the adapter through a contract test double and does not claim live database verification.

## Layout

```text
docify/
  api.py           Local FastAPI service and review sessions
  cli.py           Analyze, review, and preview commands
  config.py        Startup .env loading without exposing credentials
  parsers.py       Format adapters and source locations
  inference.py     Profiles, schema inference, and mapping evidence
  models.py        Target schema and approved mapping contracts
  engine.py        Strict conversion, validation, duplicate handling, audit
  mongo.py         Unique indexes, generated validators, batch upserts
  static/          Local review interface and bundled demo files
examples/          Synthetic student data and labeled fixtures
tests/             Parser, inference, validation, API, and import tests
scripts/           Reproducible examples and regression evaluation
```

## Current boundaries

This is a local development milestone. The server binds to `127.0.0.1`, checks the host header, blocks cross-origin writes, and keeps database credentials on the server. It has no accounts or authentication and should not be exposed publicly. Sessions live in memory, expire after one hour, and disappear when the process restarts. Run one worker. Five simultaneous sessions are allowed; discard old sessions to free them.

Uploads support at most 10 files, 10 MiB per file, 25 MiB per session, 25,000 records per session, and 500 source fields. Limits cap prototype work; the pipeline is not streaming end to end. Large-file ingestion, durable jobs, authentication, schema discovery directly from MongoDB, XML, PDF extraction, OCR, LLM assistance, and a production deployment are not implemented. Workbooks must be values-only; formulas are rejected. Legacy `.xls` and arbitrary JSON wrapper formats need an adapter.

## Primary references

- [PyMongo bulk writes](https://www.mongodb.com/docs/languages/python/pymongo-driver/current/crud/bulk-write/)
- [MongoDB schema validation](https://www.mongodb.com/docs/manual/core/schema-validation/)
- [PyMongo indexes](https://www.mongodb.com/docs/languages/python/pymongo-driver/current/indexes/)
