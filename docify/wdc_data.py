"""Offline WDC T2D-SM-WH adapter. Column indices, not labels, define identity."""
from __future__ import annotations

from collections import defaultdict
import csv
from dataclasses import dataclass
import hashlib
import io
from pathlib import Path, PurePosixPath
import re
import stat
import zipfile

from pydantic import Field, field_validator, model_validator

from .evaluation import Artifact, StrictModel, artifact_bytes, strict_json
from .inference import normalize, profile_dataset, rank_candidates
from .matching_model import Identity, digest
from .models import Dataset, FieldSpec, SourceRecord, TargetSchema
from .parsers import MAX_BYTES, MAX_FIELDS, MAX_RECORDS
from .training import publish

SPLITS = {"train": "train", "valid": "development", "test": "test"}
MAX_ARCHIVE = 32 * 1024 * 1024
MAX_EXPANDED = 64 * 1024 * 1024
LABEL_COLUMNS = {"table_name", "column_name_left", "column_index_left", "column_name_right", "column_index_right", "label"}
MEMBER = re.compile(r"^(train|valid|test)/(?:((?:webtables|dbpedia_tables))/([A-Za-z0-9_-]{1,64})\.csv|(train|valid|test)_correspondences\.csv)$")


class PairCase(StrictModel):
    table_name: str = Field(pattern=r"^[A-Za-z0-9_-]{1,64}$")
    split: str
    source: Artifact
    target: Artifact
    labels: Artifact

    @field_validator("split")
    @classmethod
    def known_split(cls, value):
        if value not in SPLITS.values():
            raise ValueError("Unknown WDC split")
        return value


class WDCManifest(StrictModel):
    format: str
    format_version: int
    archive: Artifact
    cases: list[PairCase] = Field(min_length=3, max_length=250)

    @model_validator(mode="after")
    def valid_format(self):
        if self.format != "docify.wdc-pairs" or self.format_version != 1:
            raise ValueError("Unsupported WDC manifest")
        if len({c.table_name for c in self.cases}) != len(self.cases):
            raise ValueError("WDC table pairs must have unique names across splits")
        if {c.split for c in self.cases} != set(SPLITS.values()):
            raise ValueError("WDC archive needs train, valid and test pairs")
        return self


def archive_entries(raw):
    if len(raw) > MAX_ARCHIVE:
        raise ValueError("WDC ZIP exceeds 32 MiB")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            entries = archive.infolist()
            if len(entries) > 1000 or sum(e.file_size for e in entries) > MAX_EXPANDED:
                raise ValueError("WDC ZIP exceeds 1,000 entries or 64 MiB expanded")
            names = set()
            result = {}
            for item in entries:
                name = item.filename
                path = PurePosixPath(name)
                if (name in names or path.is_absolute() or ".." in path.parts or "\\" in name or "\x00" in item.orig_filename
                        or stat.S_ISLNK(item.external_attr >> 16) or item.flag_bits & 1):
                    raise ValueError("Unsafe, duplicate, linked or encrypted WDC ZIP entry")
                names.add(name)
                if item.is_dir():
                    allowed = {f"{s}{suffix}" for s in SPLITS for suffix in ("", "/webtables", "/dbpedia_tables", "/.ipynb_checkpoints")}
                    if name.rstrip("/") not in allowed | {".ipynb_checkpoints"}:
                        raise ValueError("Unexpected WDC ZIP directory")
                    continue
                match = MEMBER.fullmatch(name)
                if not match or match[4] and match[4] != match[1] or item.file_size > MAX_BYTES:
                    raise ValueError("Unexpected or oversized WDC ZIP member")
                # Nothing is extracted. ZIP CRC and real expanded length are checked on read.
                data = archive.read(item)
                if len(data) > MAX_BYTES:
                    raise ValueError("Oversized expanded WDC member")
                result[name] = data
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError) as error:
        raise ValueError(f"Invalid WDC ZIP: {error}") from error
    return result


def specs_from_entries(entries):
    cases = []
    def artifact(name):
        if name not in entries:
            raise ValueError(f"Missing WDC member: {name}")
        return {"path": name, "sha256": hashlib.sha256(entries[name]).hexdigest()}
    for source_split, split in SPLITS.items():
        left = {n.rsplit("/", 1)[-1][:-4] for n in entries if n.startswith(source_split + "/webtables/")}
        right = {n.rsplit("/", 1)[-1][:-4] for n in entries if n.startswith(source_split + "/dbpedia_tables/")}
        if not left or left != right:
            raise ValueError("WDC source and target table names must pair exactly within each split")
        for name in sorted(left):
            cases.append(PairCase(table_name=name, split=split,
                source=artifact(f"{source_split}/webtables/{name}.csv"),
                target=artifact(f"{source_split}/dbpedia_tables/{name}.csv"),
                labels=artifact(f"{source_split}/{source_split}_correspondences.csv")))
    return cases


def overlaps(cases, identities):
    groups = {i.source_group for i in identities}
    hashes = {value for i in identities for value in (i.source_sha256, i.schema_sha256)}
    return [c for c in cases if "wdc:" + c.table_name in groups or c.source.sha256 in hashes or c.target.sha256 in hashes]


def identity(case):
    return Identity(case_id=case.table_name, source_group="wdc:" + case.table_name,
        source_sha256=case.source.sha256, schema_sha256=case.target.sha256,
        labels_sha256=case.labels.sha256, data_kind="real")


def prepare_wdc(archive_path: Path, *, output: Path):
    if output.exists():
        raise ValueError("Choose a new output directory; existing experiments are never overwritten")
    with archive_path.open("rb") as handle:
        raw = handle.read(MAX_ARCHIVE + 1)
    entries = archive_entries(raw)
    cases = specs_from_entries(entries)
    sha = hashlib.sha256(raw).hexdigest()
    manifest = WDCManifest(format="docify.wdc-pairs", format_version=1,
        archive=Artifact(path="archive.zip", sha256=sha), cases=cases)
    training = [identity(c) for c in cases if c.split == "train"]
    selection = [identity(c) for c in cases if c.split in {"train", "development"}]
    if overlaps([c for c in cases if c.split == "development"], training):
        raise ValueError("Development table bytes overlap training; revise the source protocol before fitting")
    excluded = overlaps([c for c in cases if c.split == "test"], selection)
    report = {"format": "docify.wdc-audit", "archive_sha256": sha,
        "splits": {s: {"table_pairs": sum(c.split == s for c in cases), "tables": 2 * sum(c.split == s for c in cases)} for s in SPLITS.values()},
        "test_pairs_overlapping_train_or_development": [c.table_name for c in excluded],
        "overlap_detection": "Exact table byte hashes, checked across both source/target roles, plus pair IDs; not semantic independence",
        "notes": ["Labels are hashed but not parsed during preparation. Official split assignments are preserved.",
            "Ground truth labels sampled column pairs only. Unlisted pairs remain unknown.",
            "No row conversion truth, application approvals or database operations are created."]}
    # The bounded original archive is copied without altering its tables, labels or encoding.
    publish(output, {"manifest.json": manifest.model_dump(), "audit.json": report,
        "README.md": "# WDC mapping-only corpus\n\nSee audit.json for split counts and exact-byte overlap. Train on train; select thresholds on development. Test overlap defaults to an error. No conversion labels are invented.\n"})
    (output / "archive.zip").write_bytes(raw)
    return report


def load_wdc(path: Path):
    with path.open("rb") as handle:
        raw = handle.read(2 * 1024 * 1024 + 1)
    if len(raw) > 2 * 1024 * 1024:
        raise ValueError("WDC manifest exceeds 2 MiB")
    manifest = WDCManifest.model_validate(strict_json(raw))
    entries = archive_entries(artifact_bytes(path.parent, manifest.archive, MAX_ARCHIVE))
    actual = specs_from_entries(entries)
    if manifest.cases != actual:
        raise ValueError("WDC manifest cases or member hashes differ from the archive")
    return manifest, hashlib.sha256(raw).hexdigest(), entries


def csv_records(raw):
    try:
        yield from csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
    except csv.Error as error:
        raise ValueError(f"Invalid WDC CSV: {error}") from error


def parse_table(raw):
    reader = csv_records(raw)
    headers = next(reader, [])
    if not 1 <= len(headers) <= MAX_FIELDS:
        raise ValueError("WDC table needs 1–500 columns")
    if any(len(h) > 2000 or "\x00" in h for h in headers):
        raise ValueError("Invalid WDC column header")
    rows = []
    for row in reader:
        if not row: continue
        if len(row) != len(headers):
            raise ValueError("Ragged WDC table would lose positional column identity")
        if len(rows) >= MAX_RECORDS:
            raise ValueError("WDC table exceeds 25,000 records")
        rows.append(row)
    if not rows:
        raise ValueError("WDC table needs instance rows for feature inference")
    return headers, rows


def column_profiles(headers, rows):
    result = []
    for index, header in enumerate(headers):
        # Profile one column at a time, preserving even duplicate/raw headers by index.
        records = [SourceRecord("column", "wdc.csv", str(n), {header: row[index]}, {header: row[index]}) for n, row in enumerate(rows)]
        result.append(profile_dataset(Dataset("column", "wdc.csv", "csv", records))["fields"][0])
    return result


@dataclass
class PairData:
    spec: PairCase
    left_headers: list[str]
    right_headers: list[str]
    profiles: list[dict]
    targets: list[TargetSchema]
    labels: dict[tuple[int, int], int]
    records: int


def collect_pairs(manifest, entries, split):
    specs = [c for c in manifest.cases if c.split == split]
    if not specs:
        raise ValueError(f"No WDC pairs belong to split {split}")
    path = specs[0].labels.path
    records = csv_records(entries[path])
    headers = next(records, [])
    if (not headers or len(headers) != len(set(headers))
            or set(headers) not in (LABEL_COLUMNS, LABEL_COLUMNS | {""})):
        raise ValueError("Invalid WDC correspondence CSV columns")
    labels = defaultdict(dict)
    known = {c.table_name for c in specs}
    for n, values in enumerate(records):
        if len(values) != len(headers):
            raise ValueError("Invalid WDC correspondence row width")
        row = dict(zip(headers, values))
        if n >= 50_000 or row["table_name"] not in known:
            raise ValueError("Invalid, unknown-table or excessive WDC annotations")
        if row["label"] not in {"0", "1"} or any(not re.fullmatch(r"0|[1-9][0-9]{0,3}", row[k]) for k in ("column_index_left", "column_index_right")):
            raise ValueError("WDC labels need integer indices and binary labels")
        key = (int(row["column_index_left"]), int(row["column_index_right"]))
        group = labels[row["table_name"]]
        if key in group:
            raise ValueError("Duplicate WDC labeled column pair")
        group[key] = row
    result, total_records, total_candidates = [], 0, 0
    for case in specs:
        left, rows = parse_table(entries[case.source.path])
        right, target_rows = parse_table(entries[case.target.path])
        total_records += len(rows) + len(target_rows)
        total_candidates += len(left) * len(right)
        if len(left) * len(right) > 25_000 or total_records > 100_000 or total_candidates > 50_000:
            raise ValueError("WDC split exceeds record/candidate budgets")
        truth = {}
        for (i, j), row in labels[case.table_name].items():
            if (i >= len(left) or j >= len(right) or row["column_name_left"] != left[i]
                    or row["column_name_right"] != right[j]):
                raise ValueError("WDC annotation index/header does not match its table")
            truth[i, j] = int(row["label"])
        if not truth:
            raise ValueError("WDC table pair has no labeled correspondences")
        target_profiles = column_profiles(right, target_rows)
        targets = [TargetSchema(fields=[FieldSpec(name=normalize(header), aliases=[header], type=p["inferred_type"])])
            for header, p in zip(right, target_profiles)]
        result.append(PairData(case, left, right, column_profiles(left, rows), targets, truth, len(rows) + len(target_rows)))
    return result


def candidates(case, method="hybrid"):
    return {(i, j): rank_candidates(profile, schema, method)[0]
        for i, profile in enumerate(case.profiles) for j, schema in enumerate(case.targets)}


def implementation_hash():
    from .matching_model import feature_hash
    return digest({"inference.py": feature_hash(), "wdc_data.py": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()})
