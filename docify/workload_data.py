"""Reproducible synthetic relational workload and independently queried SQL oracle."""
from __future__ import annotations

import csv
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import sqlite3

from pydantic import Field, StrictInt, model_validator

from .benchmark_support import file_sha, read_json, write_json
from .evaluation import StrictModel
from .matching_model import digest

FIELDS = {"students": ("student_id", "name", "email", "department"),
    "courses": ("course_id", "title", "department", "credits"),
    "enrollments": ("enrollment_id", "student_id", "course_id", "term", "grade")}
KEYS = {name: fields[0] for name, fields in FIELDS.items()}
ALIASES = {"students": ("learner_id", "full_name", "email_address", "academic_department"),
    "courses": ("class_id", "course_title", "subject_department", "credit_hours"),
    "enrollments": ("registration_id", "learner_id", "class_id", "semester", "final_grade")}
DEPARTMENTS = ("Computing", "Business", "Health", "Engineering", "Arts")
MAX_FILE = 256 * 1024 * 1024


class School(StrictModel):
    enrollments: StrictInt = Field(ge=100, le=1_000_000)
    seed: StrictInt = Field(default=42, ge=0, le=2**31-1)
    variant: str = Field(default="clean", pattern=r"^(clean|aliases)$")
    distribution: str = Field(default="uniform", pattern=r"^(uniform|skewed)$")

    @property
    def students(self): return max(20, self.enrollments // 5)

    @property
    def courses(self): return max(10, int(math.sqrt(self.enrollments) / 2))


class Source(StrictModel):
    path: str
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    rows: StrictInt = Field(ge=1, le=1_000_000)
    headers: list[str] = Field(min_length=4, max_length=5)


class Corpus(StrictModel):
    format: str = "docify.school-workload"
    format_version: StrictInt = 1
    data_kind: str = "synthetic-engineering"
    config: School
    sources: dict[str, Source]
    family: str

    @model_validator(mode="after")
    def valid(self):
        if self.format != "docify.school-workload" or self.format_version != 1 or self.data_kind != "synthetic-engineering":
            raise ValueError("Unsupported practical corpus format")
        if set(self.sources) != set(FIELDS): raise ValueError("School corpus needs exactly three source tables")
        for name, source in self.sources.items():
            headers = FIELDS[name] if self.config.variant == "clean" else ALIASES[name]
            if source.path != name + ".csv" or source.headers != list(headers) or source.rows != getattr(self.config, name):
                raise ValueError("Source definition differs from the supported synthetic generator")
        if self.family != 'synthetic-school-v1': raise ValueError("All variants/scales/seeds share one synthetic generator family")
        return self


def identifier(prefix, seed, n): return f"{prefix}{seed:010d}_{n:08d}"


def canonical_rows(config, table):
    """Pure generator; no mappings, physical layouts or MongoDB queries are used."""
    for n in range(getattr(config, table)):
        if table == "students":
            yield {"student_id": identifier("S", config.seed, n), "name": f"Student {n}",
                "email": f"s{config.seed}_{n}@example.invalid", "department": DEPARTMENTS[n % len(DEPARTMENTS)]}
        elif table == "courses":
            yield {"course_id": identifier("C", config.seed, n), "title": f"Course {n}",
                "department": DEPARTMENTS[(n + 1) % len(DEPARTMENTS)], "credits": 1 + n % 4}
        else:
            student = (n * 7 + config.seed) % config.students
            course = (n * 13 + config.seed) % config.courses
            if config.distribution == "skewed" and n % 10 < 6: course = 0
            yield {"enrollment_id": identifier("E", config.seed, n), "student_id": identifier("S", config.seed, student),
                "course_id": identifier("C", config.seed, course), "term": f"202{4 + n % 3}-{('Spring','Fall')[n % 2]}",
                "grade": 40 + (n * 17 + config.seed) % 61}


def prepare_school(*, output, rows=1000, seed=42, variant="clean", distribution="uniform"):
    if output.exists(): raise ValueError("Choose a new workload corpus directory")
    config = School(enrollments=rows, seed=seed, variant=variant, distribution=distribution)
    output.parent.mkdir(parents=True, exist_ok=True); output.mkdir(mode=0o700)
    sources = {}
    for name, fields in FIELDS.items():
        headers = fields if variant == "clean" else ALIASES[name]
        path = output / (name + ".csv")
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle); writer.writerow(headers)
            writer.writerows([row[f] for f in fields] for row in canonical_rows(config, name))
        sources[name] = Source(path=path.name, sha256=file_sha(path), rows=getattr(config, name), headers=list(headers))
    corpus = Corpus(config=config, sources=sources, family='synthetic-school-v1')
    write_json(output / "manifest.json", corpus.model_dump())
    return corpus.model_dump()


def load_school(path):
    corpus = Corpus.model_validate(read_json(path))
    for source in corpus.sources.values():
        file = path.parent / source.path
        if file.is_symlink() or not file.is_file() or file.stat().st_size > MAX_FILE or file_sha(file) != source.sha256:
            raise ValueError("Workload source file identity, type or byte budget differs")
    return corpus, file_sha(path)


def source_rows(manifest, corpus, name):
    source = corpus.sources[name]
    with (manifest.parent / source.path).open(encoding="utf-8", newline="") as handle:
        reader = csv.reader(handle, strict=True)
        if next(reader, None) != source.headers: raise ValueError("Workload CSV headers changed")
        count = 0
        for values in reader:
            count += 1
            if count > source.rows or len(values) != len(source.headers) or any(len(v) > 2048 for v in values):
                raise ValueError("Invalid workload CSV row or field budget")
            yield values
        if count != source.rows: raise ValueError("Workload CSV row count differs")


def sql_connection(path):
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys=ON")
    return connection


def create_stage(path):
    if path.exists(): raise ValueError("Staging files are never overwritten")
    connection = sql_connection(path)
    connection.executescript('''
        CREATE TABLE students(student_id TEXT PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL, department TEXT NOT NULL);
        CREATE TABLE courses(course_id TEXT PRIMARY KEY, title TEXT NOT NULL, department TEXT NOT NULL, credits INTEGER NOT NULL CHECK(credits BETWEEN 1 AND 4));
        CREATE TABLE enrollments(enrollment_id TEXT PRIMARY KEY, student_id TEXT NOT NULL REFERENCES students(student_id),
          course_id TEXT NOT NULL REFERENCES courses(course_id), term TEXT NOT NULL, grade INTEGER NOT NULL CHECK(grade BETWEEN 0 AND 100));
        CREATE INDEX by_student ON enrollments(student_id, enrollment_id);
        CREATE INDEX by_course ON enrollments(course_id, enrollment_id);
        CREATE INDEX by_term ON enrollments(term, course_id);
    ''')
    return connection


def insert_stage(connection, table, rows):
    fields = FIELDS[table]
    connection.executemany(f"INSERT INTO {table} VALUES ({','.join('?' for _ in fields)})", ([r[f] for f in fields] for r in rows))


def stage_rows(connection, table):
    for row in connection.execute(f"SELECT * FROM {table} ORDER BY {KEYS[table]}"): yield dict(row)


def fact_digest(connection):
    checksum = hashlib.sha256(); counts = {}
    for table in FIELDS:
        counts[table] = 0
        for row in stage_rows(connection, table):
            counts[table] += 1
            checksum.update((table + json.dumps(row, sort_keys=True, ensure_ascii=False, separators=(",", ":")) + "\n").encode())
    return {"sha256": checksum.hexdigest(), "counts": counts}


def build_stage(manifest, corpus, mappings, destination):
    """Validate all input rows against generator truth; never repair silently."""
    connection = create_stage(destination)
    try:
        for table, fields in FIELDS.items():
            mapping = mappings[table]
            if sorted(v for v in mapping.values() if v is not None) != sorted(fields):
                raise ValueError("Required mappings are missing, duplicated or incorrect")
            def converted():
                for values, expected in zip(source_rows(manifest, corpus, table), canonical_rows(corpus.config, table), strict=True):
                    row = {mapping[i]: value for i, value in enumerate(values) if mapping.get(i) is not None}
                    for key in ("grade", "credits"):
                        if key in row:
                            if not row[key].isdigit(): raise ValueError("Invalid integer conversion")
                            row[key] = int(row[key])
                    if row != expected: raise ValueError("Mapped business facts differ from independent generator truth")
                    yield row
            insert_stage(connection, table, converted())
        connection.commit()
        return fact_digest(connection)
    except Exception:
        connection.close()
        raise
    finally:
        connection.close()


def oracle_mappings(corpus):
    return {table: {i: name for i, name in enumerate(FIELDS[table])} for table in corpus.sources}
