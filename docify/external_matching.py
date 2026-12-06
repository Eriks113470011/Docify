"""Pinned external proposals and shared positional, partial-label scoring."""
from __future__ import annotations

import csv
import hashlib
import io
import math

from .evaluation import ratio
from .external_resources import configure_offline_nltk
from .wdc_data import parse_table
from .wdc_experiments import pair_metrics

CONFIGURATIONS = {
    "valentine-coma-schema": {"class": "Coma", "parameters": {"max_n": 0, "use_instances": False,
        "use_schema": True, "delta": .15, "threshold": 0., "instance_weight": 1.}},
    "valentine-coma-values": {"class": "Coma", "parameters": {"max_n": 0, "use_instances": True,
        "use_schema": True, "delta": .15, "threshold": 0., "instance_weight": 1.}},
    "valentine-cupid": {"class": "Cupid", "parameters": {"leaf_w_struct": .2, "w_struct": .2,
        "th_accept": .7, "th_high": .6, "th_low": .35, "c_inc": 1.2, "c_dec": .9, "th_ns": .7, "process_num": 1}},
    "valentine-distribution": {"class": "DistributionBased", "parameters": {"threshold1": .15,
        "threshold2": .15, "quantiles": 256, "process_num": 1, "use_bloom_filters": False}},
}


def sampled_entries(manifest, entries, split, excluded, sample_rows):
    """Apply an identical row window and cell clipping before any method profiles data."""
    if type(sample_rows) is not int or not 1 <= sample_rows <= 1000:
        raise ValueError("Sample rows must be an integer in 1..1000")
    result, inventory = dict(entries), {}
    for case in manifest.cases:
        if case.split != split or case.table_name in excluded:
            continue
        for artifact in (case.source, case.target):
            if artifact.path in inventory:
                continue
            headers, rows = parse_table(entries[artifact.path])
            if any(not h.strip() for h in headers) or len(set(headers)) != len(headers):
                raise ValueError("External comparisons require nonempty unique raw headers; no silent renaming or exclusions")
            text = io.StringIO(newline="")
            writer = csv.writer(text)
            writer.writerow(headers)
            chosen = [[value[:160] for value in row] for row in rows[:sample_rows]]
            writer.writerows(chosen)
            result[artifact.path] = text.getvalue().encode("utf-8")
            inventory[artifact.path] = {"sha256": hashlib.sha256(result[artifact.path]).hexdigest(),
                "rows": len(chosen), "original_rows": len(rows), "columns": len(headers)}
    if sum(len(result[path]) for path in inventory) > 8 * 1024 * 1024:
        raise ValueError("Shared sampled input exceeds 8 MiB")
    return result, inventory


def external_scores(cases, entries, method, resources):
    if method not in CONFIGURATIONS:
        raise ValueError("Unknown external matching configuration")
    configure_offline_nltk(resources)
    import pandas as pd
    from valentine import valentine_match, algorithms
    config = CONFIGURATIONS[method]
    output = {}
    for case in cases:
        left, rows = parse_table(entries[case.spec.source.path])
        right, targets = parse_table(entries[case.spec.target.path])
        matcher = getattr(algorithms, config["class"])(**config["parameters"])
        matches = valentine_match([pd.DataFrame(rows, columns=left), pd.DataFrame(targets, columns=right)],
            matcher, df_names=["source", "target"], instance_sample_size=None)
        indices_left, indices_right = {h: i for i, h in enumerate(left)}, {h: i for i, h in enumerate(right)}
        scores = {}
        for pair, value in matches.items():
            if (pair.source_table, pair.target_table) == ("source", "target"):
                a, b = pair.source_column, pair.target_column
            elif (pair.source_table, pair.target_table) == ("target", "source"):
                a, b = pair.target_column, pair.source_column
            else:
                raise ValueError("External matcher returned an unexpected table identity")
            if a not in indices_left or b not in indices_right:
                raise ValueError("External matcher returned an unknown column identity")
            key, value = (indices_left[a], indices_right[b]), float(value)
            if not math.isfinite(value) or not 0 <= value <= 1:
                raise ValueError("External matcher returned an invalid similarity")
            if key in scores:
                raise ValueError("External matcher returned duplicate directional proposals")
            scores[key] = value
        output[case.spec.table_name] = scores
    return output


def prediction_rows(cases, scores, *, method, threshold):
    """Missing proposals have null scores, never synthetic zero similarities."""
    for case in cases:
        values = scores[case.spec.table_name]
        valid = {(i, j) for i in range(len(case.left_headers)) for j in range(len(case.right_headers))}
        if not set(values) <= valid:
            raise ValueError("Scorer returned a column index outside the candidate space")
        for i, j in sorted(valid):
            value = values.get((i, j))
            if value is not None and (not math.isfinite(value) or not 0 <= value <= 1):
                raise ValueError("Scorer returned an invalid finite score")
            returned = (i, j) in values
            yield {"table_pair": case.spec.table_name, "split": case.spec.split, "method": method,
                "source_index": i, "source_header": case.left_headers[i], "target_index": j,
                "target_header": case.right_headers[j], "label": case.labels.get((i, j)),
                "score": value, "returned": returned, "predicted": returned and (threshold is None or value >= threshold),
                "confirmed": False}


def summarize(rows):
    labeled = [r for r in rows if r["label"] is not None]
    result = pair_metrics(labeled)
    unknown = [r for r in rows if r["label"] is None]
    groups = {}
    for row in rows:
        groups.setdefault(row["table_pair"], []).append(row)
    ranks, complete = [], []
    for own in groups.values():
        if all(r["label"] is not None for r in own):
            complete.append(all(r["predicted"] == bool(r["label"]) for r in own))
        by_source = {}
        for row in own:
            if row["returned"]:
                by_source.setdefault(row["source_index"], []).append(row)
        for row in own:
            if row["label"] == 1:
                ranked = sorted(by_source.get(row["source_index"], []), key=lambda r: (-r["score"], r["target_index"]))
                ranks.append(next((i + 1 for i, item in enumerate(ranked) if item["target_index"] == row["target_index"]), None))
    result.update(total_candidate_pairs=len(rows), labeled_pairs=len(labeled), unknown_pairs=len(unknown),
        returned_pairs=sum(r["returned"] for r in rows),
        unknown_positive_proposals_requiring_review=sum(r["predicted"] for r in unknown),
        all_positive_proposals_requiring_review=sum(r["predicted"] for r in rows),
        returned_list_positive_recall_at_1=ratio(sum(r is not None and r <= 1 for r in ranks), len(ranks)),
        returned_list_positive_recall_at_3=ratio(sum(r is not None and r <= 3 for r in ranks), len(ranks)),
        fully_labeled_table_pairs=len(complete), complete_proposal_set_accuracy=ratio(sum(complete), len(complete)))
    return result
