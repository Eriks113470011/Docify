import io
import json

import pytest
from openpyxl import Workbook

from docify.parsers import ParseError, parse_file


def test_csv_preserves_identifiers_bom_and_multiline_location():
    data = '\ufeffID,Note\n0012,"hello\nworld"\n0013,next\n'.encode()
    result = parse_file("input.csv", data)
    assert result.records[0].raw == {"ID": "0012", "Note": "hello\nworld"}
    assert result.records[0].location == "line 2"
    assert result.records[1].location == "line 4"


@pytest.mark.parametrize("name,content", [("input.csv", b"x,x\n1,2"), ("input.csv", b"x,y\n1,2,3"),
                                       ("input.json", b'{"id":1,"id":2}'), ("input.json", b"[1,2]"),
                                       ("input.json", b'[{"a.b":1}]'), ("input.txt", b"data"),
                                       ("empty.csv", b"id,name\n"), ("input.json", b'{"x":NaN}'),
                                       ("input.json", b'{"x":1e999}'), ("input.json", b'{"x":[{"$bad":1}]}')])
def test_invalid_inputs_fail_without_silent_data_loss(name, content):
    with pytest.raises(ParseError):
        parse_file(name, content)


def test_json_nested_fields_arrays_and_provenance():
    raw = {"student": {"id": "001"}, "tags": ["a", "b"]}
    result = parse_file("records.json", json.dumps([raw]).encode(), "source_2")
    assert result.records[0].values == {"student.id": "001", "tags": ["a", "b"]}
    assert result.records[0].raw == raw
    assert result.records[0].source["location"] == "/0"


def test_xlsx_multiple_sheets_and_formula_rejection():
    book = Workbook()
    for sheet in [book.active, book.create_sheet("Second")]:
        sheet.append(["id", "value"])
        sheet.append(["001", 2])
    stream = io.BytesIO(); book.save(stream)
    assert len(parse_file("x.xlsx", stream.getvalue()).records) == 2
    book.active["B2"] = "=1+1"
    stream = io.BytesIO(); book.save(stream)
    with pytest.raises(ParseError, match="formulas"):
        parse_file("x.xlsx", stream.getvalue())


def test_jsonl_line_numbers_and_tsv():
    assert parse_file("x.jsonl", b'\n{"id":"01"}\n').records[0].location == "line 2"
    assert parse_file("x.tsv", b"id\tvalue\n01\t2").records[0].raw["id"] == "01"
