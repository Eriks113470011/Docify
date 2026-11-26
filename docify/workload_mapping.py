"""Frozen column models feed one common, explicitly declared design policy."""
from __future__ import annotations

import csv
import hashlib
import io
from itertools import islice
import time

from .evaluation import Artifact
from .models import FieldSpec, TargetSchema
from .wdc_data import PairCase, PairData, column_profiles
from .wdc_experiments import score_benchmark_model, model_kind
from .workload_data import FIELDS, School, canonical_rows, source_rows

FIVE_MODELS = ("gradient-boosting", "tfidf", "tfidf-rules", "semantic", "semantic-rules")
SAMPLE_ROWS = 64


def csv_bytes(headers, rows):
    output = io.StringIO(newline="")
    writer = csv.writer(output); writer.writerow(headers); writer.writerows(rows)
    return output.getvalue().encode()


def mapping_cases(manifest, corpus):
    cases, entries = [], {}
    # Target examples use a disjoint seed, never copied source cells or mapping truth.
    reference = School(enrollments=1000, seed=(corpus.config.seed + 1_000_003) % 2**31)
    for name, fields in FIELDS.items():
        left = list(islice(source_rows(manifest, corpus, name), SAMPLE_ROWS))
        right = [[str(row[field]) for field in fields] for row in islice(canonical_rows(reference, name), SAMPLE_ROWS)]
        source_name, target_name = f"source-{name}.csv", f"reference-{name}.csv"
        entries[source_name] = csv_bytes(corpus.sources[name].headers, left)
        entries[target_name] = csv_bytes(fields, right)
        def artifact(path): return Artifact(path=path, sha256=hashlib.sha256(entries[path]).hexdigest())
        spec = PairCase(table_name="school-" + name, split="development", source=artifact(source_name),
            target=artifact(target_name), labels=Artifact(path="no-labels-used.json", sha256="0"*64))
        profiles = column_profiles(list(fields), right)
        targets = [TargetSchema(fields=[FieldSpec(name=header, aliases=[header], type=profile["inferred_type"])])
            for header, profile in zip(fields, profiles)]
        cases.append(PairData(spec, corpus.sources[name].headers, list(fields), column_profiles(corpus.sources[name].headers, left),
            targets, {}, len(left) + len(right)))
    return cases, entries


def resolve_mapping(case, scores, threshold, margin):
    """Top target above frozen threshold and margin, then deterministic target collision resolution."""
    choices, details = {}, []
    for i, header in enumerate(case.left_headers):
        ranked = sorted(((float(scores[i,j]), j) for j in range(len(case.right_headers))), key=lambda v: (-v[0], v[1]))
        best, j = ranked[0]; gap = best - ranked[1][0] if len(ranked)>1 else best
        accepted = best >= threshold and gap >= margin
        choices[i] = j if accepted else None
        details.append({"source_index": i, "source_header": header, "target": case.right_headers[j] if accepted else None,
            "top_target": case.right_headers[j], "score": best, "margin": gap, "threshold": threshold, "reason": "above-threshold-and-margin" if accepted else "abstained"})
    winners = {}
    for i,j in choices.items():
        if j is None: continue
        if j not in winners or scores[i,j] > scores[winners[j],j]: winners[j] = i
    for i,j in choices.items():
        if j is not None and winners[j] != i:
            choices[i] = None; details[i]["target"] = None; details[i]["reason"] = "target-collision"
    return {i: case.right_headers[j] if j is not None else None for i,j in choices.items()}, details


def run_mapper(cases, entries, model, *, encoder_path, margin=0., oracle_assisted=False):
    if model_kind(model) not in FIVE_MODELS: raise ValueError("Practical comparison accepts the five declared model kinds")
    started = time.perf_counter(); details = {}
    scores = score_benchmark_model(cases, entries, model, encoder_path=encoder_path, details=details)
    score_seconds = time.perf_counter() - started
    mappings, diagnostics = {}, {}
    correct = incorrect = abstained = corrections = 0
    for case in cases:
        name = case.spec.table_name.removeprefix("school-")
        mapping, rows = resolve_mapping(case, scores[case.spec.table_name], model.definition.threshold, margin)
        # Oracle is consulted only after inference, for audit and the explicit assisted arm.
        for i, expected in enumerate(FIELDS[name]):
            actual = mapping[i]
            correct += actual == expected; abstained += actual is None
            incorrect += actual is not None and actual != expected
            if oracle_assisted and actual != expected:
                mapping[i] = expected; corrections += 1
                rows[i]["oracle_assisted_target"] = expected
        mappings[name] = mapping; diagnostics[name] = rows
    return mappings, {"model": model_kind(model), "definition_sha256": model.sha256, "threshold": model.definition.threshold,
        "minimum_margin": margin, "scoring_seconds": score_seconds, "sample_rows_per_table": SAMPLE_ROWS,
        "column_count": sum(len(f) for f in FIELDS.values()), "correct": correct, "incorrect": incorrect,
        "abstained": abstained, "oracle_corrections": corrections, "oracle_assisted": oracle_assisted,
        "decisions": diagnostics, "semantic_encoder": details or None,
        "scope": "Column mapping against a supplied canonical schema with independent reference examples; not learned physical design. Oracle-assisted results are separately labeled and are not automatic model success or measured human effort."}
