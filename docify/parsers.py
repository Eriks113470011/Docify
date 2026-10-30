"""Format adapters. No type conversion occurs in this layer."""
from __future__ import annotations

import csv
import io
import json
import math
import zipfile
from datetime import date, datetime
from pathlib import Path
from typing import Any
from xml.etree.ElementTree import ParseError as XMLParseError

from .models import Dataset, SourceRecord

MAX_BYTES = 10 * 1024 * 1024
MAX_RECORDS = 25_000
MAX_FIELDS = 500


class ParseError(ValueError):
    pass


def flatten(record: dict, prefix: str = "", depth: int = 0) -> dict:
    if depth > 20:
        raise ParseError("JSON nesting exceeds 20 levels")
    result = {}
    for key, value in record.items():
        if not isinstance(key, str) or not key or "." in key or key.startswith("$") or "\x00" in key:
            raise ParseError("JSON keys must be nonempty strings without dots, NUL, or a leading $")
        path = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict) and value:
            result.update(flatten(value, path, depth + 1))
        else:
            result[path] = value
        if len(result) > MAX_FIELDS:
            raise ParseError(f"More than {MAX_FIELDS} fields per record")
    return result


def _headers(values) -> list[str]:
    headers = [str(value).strip() if value is not None else "" for value in values]
    if not headers or any(not value for value in headers):
        raise ParseError("Every column needs a nonempty header")
    if len(headers) != len(set(headers)):
        raise ParseError("Duplicate column headers would lose data; rename them first")
    if len(headers) > MAX_FIELDS:
        raise ParseError(f"At most {MAX_FIELDS} columns are supported")
    return headers


def _check_json(value, depth=0):
    if depth > 20:
        raise ParseError("JSON nesting exceeds 20 levels")
    if isinstance(value, float) and not math.isfinite(value):
        raise ParseError("Nonfinite JSON number is not supported")
    if isinstance(value, dict):
        for key, child in value.items():
            if not key or "." in key or key.startswith("$") or "\x00" in key:
                raise ParseError("JSON keys must be nonempty without dots, NUL, or a leading $")
            _check_json(child, depth + 1)
    elif isinstance(value, list):
        for child in value:
            _check_json(child, depth + 1)


def parse_file(filename: str, content: bytes, dataset_id: str = "source_1") -> Dataset:
    if len(content) > MAX_BYTES:
        raise ParseError("Each upload must be 10 MiB or smaller")
    filename = Path(filename.replace("\\", "/")).name
    extension = Path(filename).suffix.lower()
    records = []

    def append(raw, location, *, nested=False):
        if len(records) >= MAX_RECORDS:
            raise ParseError(f"At most {MAX_RECORDS:,} records per file are supported")
        if not isinstance(raw, dict):
            raise ParseError(f"{location}: expected an object")
        values = flatten(raw) if nested else dict(raw)
        records.append(SourceRecord(dataset_id, filename, location, raw, values))

    try:
        if extension in {".csv", ".tsv"}:
            text = content.decode("utf-8-sig")
            delimiter = "\t" if extension == ".tsv" else ","
            reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
            headers = _headers(next(reader, []))
            while True:
                line = reader.line_num + 1
                row = next(reader, None)
                if row is None:
                    break
                if not row or all(value == "" for value in row):
                    continue
                if len(row) != len(headers):
                    raise ParseError(f"line {line}: {len(row)} values for {len(headers)} headers")
                append(dict(zip(headers, row)), f"line {line}")
        elif extension in {".json", ".jsonl", ".ndjson"}:
            def unique_pairs(pairs):
                result = {}
                for key, value in pairs:
                    if key in result:
                        raise ParseError(f"Duplicate JSON key: {key}")
                    result[key] = value
                return result

            def decode(text):
                def invalid_constant(value):
                    raise ParseError(f"Nonfinite JSON number: {value}")
                result = json.loads(text, object_pairs_hook=unique_pairs, parse_constant=invalid_constant)
                _check_json(result)
                return result

            text = content.decode("utf-8-sig")
            if extension in {".jsonl", ".ndjson"}:
                for index, line in enumerate(text.splitlines(), 1):
                    if line.strip():
                        append(decode(line), f"line {index}", nested=True)
            else:
                data = decode(text)
                if isinstance(data, dict):
                    append(data, "/", nested=True)
                elif isinstance(data, list):
                    for index, record in enumerate(data):
                        append(record, f"/{index}", nested=True)
                else:
                    raise ParseError("JSON must contain an object or an array of objects")
        elif extension == ".xlsx":
            from openpyxl import load_workbook
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                if sum(item.file_size for item in archive.infolist()) > 64 * 1024 * 1024:
                    raise ParseError("Expanded workbook exceeds 64 MiB")
            workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=False)
            try:
                for sheet in workbook.worksheets:
                    if sheet.max_column and sheet.max_column > MAX_FIELDS:
                        raise ParseError(f"At most {MAX_FIELDS} columns per sheet are supported")
                    rows = sheet.iter_rows()
                    first = next(rows, None)
                    if first is None:
                        continue
                    headers = _headers([cell.value for cell in first])
                    for index, cells in enumerate(rows, 2):
                        if any(cell.data_type == "f" for cell in cells):
                            raise ParseError(f"{sheet.title}!{index}: formulas require a values-only export")
                        values = [cell.value for cell in cells]
                        if all(value is None for value in values):
                            continue
                        append(dict(zip(headers, values)), f"{sheet.title}!row {index}")
            finally:
                workbook.close()
        else:
            raise ParseError("Supported formats: .csv, .tsv, .xlsx, .json, .jsonl, .ndjson")
    except ParseError:
        raise
    except (UnicodeError, ValueError, TypeError, KeyError, XMLParseError, csv.Error, zipfile.BadZipFile, RecursionError, OverflowError) as error:
        raise ParseError(f"Cannot parse {filename}: {error}") from error
    if not records:
        raise ParseError("The file contains no data records")
    dataset = Dataset(dataset_id, filename, extension[1:], records)
    if len(dataset.fields) > MAX_FIELDS:
        raise ParseError(f"The file has more than {MAX_FIELDS} distinct source fields")
    return dataset
