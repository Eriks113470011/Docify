import csv
import io
from pathlib import Path
import zipfile


def table(headers, rows):
    text = io.StringIO(newline="")
    writer = csv.writer(text)
    writer.writerow(headers); writer.writerows(rows)
    return text.getvalue().encode()


def members():
    result = {}
    splits = {"train": ["alpha", "beta"], "valid": ["gamma"], "test": ["delta", "overlap"]}
    for split, names in splits.items():
        labels = []
        for name in names:
            left = ["record_id", "amount", "note"]
            right = ["record_id", "price"]
            token = "alpha" if name == "overlap" else name
            result[f"{split}/webtables/{name}.csv"] = table(left, [[token + "-1", "10.5", "private business value"], [token + "-2", "20.5", "discard"]])
            result[f"{split}/dbpedia_tables/{name}.csv"] = table(right, [[name + "-target", "30.5"], [name + "-target-2", "40.5"]])
            for i, j, label in [(0, 0, 1), (1, 1, 1), (0, 1, 0), (2, 0, 0)]:
                labels.append([name, left[i], i, right[j], j, label])
        result[f"{split}/{split}_correspondences.csv"] = table(
            ["table_name", "column_name_left", "column_index_left", "column_name_right", "column_index_right", "label"], labels)
    return result


def write_zip(path: Path, entries=None):
    entries = members() if entries is None else entries
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, value in entries.items(): archive.writestr(name, value)
    return path


def alter_labels(entries, split, transform):
    path = f"{split}/{split}_correspondences.csv"
    rows = list(csv.reader(io.StringIO(entries[path].decode())))
    transform(rows)
    entries[path] = table(rows[0], rows[1:])
