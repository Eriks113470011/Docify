"""Matcher adapters for one shared reviewed-import task. No labels enter scoring."""
from __future__ import annotations

import hashlib
import math
from pathlib import Path
import re
from collections import Counter

from .evaluation import Artifact
from .external_matching import external_scores
from .inference import rank_candidates
from .models import TargetSchema
from .wdc_data import PairCase, PairData, column_profiles
from .wdc_experiments import score_benchmark_model
from .import_corpus import csv_bytes

# Declared after the first development-only native-rule/COMA diagnostic.
# No label-specific exceptions, vocabulary fitting or threshold search.
PROFILE_POLICY = {"rule_weight": .35, "shape_weight": .65, "minimum_conversion_fraction": .8,
    "minimum_score": .7, "maximum_value_characters": 160, "protocol": "column-shape-and-conversion-v1"}

RULE_METHOD = "docify-hybrid"
COMA_METHOD = "valentine-coma-values"


def pair_input(case_id, dataset, reference, schema, sample_rows):
    """Both adapters receive identical first-N string rows and 160-character cells.

    Target examples are a separate supplied reference table, never gold output
    rows or copied source instances. Schema aliases are forbidden in this first
    comparison to avoid giving the native rule matcher extra matching hints.
    """
    if any(f.aliases for f in schema.fields):
        raise ValueError("Import comparison v1 requires schemas without aliases for information parity")
    if set(reference.fields) != {f.name for f in schema.fields}:
        raise ValueError("Reference columns must match the supplied destination schema")

    def table(ds):
        headers = ds.fields
        rows = [[str(r.values.get(h, ""))[:160] for h in headers] for r in ds.records[:sample_rows]]
        return headers, rows

    left, rows = table(dataset); right, target_rows = table(reference)
    entries = {"source.csv": csv_bytes(left, rows), "reference.csv": csv_bytes(right, target_rows)}
    def artifact(name): return Artifact(path=name, sha256=hashlib.sha256(entries[name]).hexdigest())
    spec = PairCase(table_name=case_id, split="development", source=artifact("source.csv"), target=artifact("reference.csv"),
        labels=Artifact(path="unused-labels.json", sha256="0"*64))
    fields = {f.name: f for f in schema.fields}
    pair = PairData(spec, left, right, column_profiles(left, rows),
        [TargetSchema(fields=[fields[h].model_copy(deep=True)]) for h in right], {}, len(rows)+len(target_rows))
    # A single-field TargetSchema cannot contain the full schema's record key.
    return pair, entries, rows


def raw_scores(pair, entries, schema, method, *, resources=None, model=None, encoder=None):
    if method == RULE_METHOD:
        target_index = {h: j for j, h in enumerate(pair.right_headers)}
        return {(i, target_index[c["target"]]): c["score"] for i, profile in enumerate(pair.profiles)
            for c in rank_candidates(profile, schema, "hybrid")}
    if method == COMA_METHOD:
        return external_scores([pair], entries, COMA_METHOD, resources)[pair.spec.table_name]
    if model is None:
        raise ValueError("Frozen import model is missing")
    return score_benchmark_model([pair], entries, model, encoder_path=encoder)[pair.spec.table_name]


def _shape(value):
    # Values themselves are never used as dictionary keys or emitted as features.
    value = str(value).strip()[:160]
    value = re.sub(r"[^\W\d_]+", "A", value, flags=re.UNICODE)
    value = re.sub(r"\d+", "9", value)
    return re.sub(r"\s+", "_", value)


def shape_profile(values):
    values = [str(v).strip()[:160] for v in values if str(v).strip()]
    counts = Counter(_shape(v) for v in values)
    n = len(values)
    return {k: v/n for k, v in counts.items()} if n else {}


def profile_refinement(pair, entries, schema, scores):
    """An optional shared refinement, tested on BOTH native rules and COMA.

    Measures formatting evidence, not value equality, units conversion, semantic
    equivalence or calibrated confidence. Only returned native pairs are eligible
    (including COMA's native filtering). It cannot invent absent COMA scores.
    """
    from .engine import convert
    from .wdc_data import parse_table
    _, left = parse_table(entries["source.csv"])
    _, right = parse_table(entries["reference.csv"])
    source_columns = [[r[i] for r in left] for i in range(len(pair.left_headers))]
    target_columns = [[r[j] for r in right] for j in range(len(pair.right_headers))]
    source_shapes = [shape_profile(values) for values in source_columns]
    target_shapes = [shape_profile(values) for values in target_columns]
    fields = {f.name: f for f in schema.fields}
    result, diagnostics = {}, []
    for (i, j), native in scores.items():
        field = fields[pair.right_headers[j]]
        present = [v for v in source_columns[i] if v.strip()]
        valid = 0
        for value in present:
            try:
                convert(value, field)
                valid += 1
            except (ValueError, TypeError, OverflowError):
                pass
        fraction = valid / len(present) if present else 0.
        a, b = source_shapes[i], target_shapes[j]
        # Histogram intersection is bounded, and is robust to a minority of
        # corrupt samples. Unknown/empty evidence supplies no positive score.
        overlap = sum(min(v, b.get(k, 0.)) for k, v in a.items())
        refined = PROFILE_POLICY["rule_weight"] * native + PROFILE_POLICY["shape_weight"] * overlap
        eligible = fraction >= PROFILE_POLICY["minimum_conversion_fraction"]
        if eligible: result[i, j] = refined
        diagnostics.append({"source": pair.left_headers[i], "target": pair.right_headers[j],
            "native_score": native, "shape_overlap": overlap, "conversion_fraction": fraction,
            "eligible": eligible, "refined_score": refined if eligible else None})
    return result, diagnostics


def resolve_import_mapping(pair, scores, threshold):
    """Native proposals, then top-1 and deterministic collision abstention.

    This is specifically a one-to-one *import* policy. Existing WDC discovery
    experiments retain their many-to-many proposal semantics. Missing COMA
    scores are absent candidates, never synthesized as zero similarities.
    """
    valid = {(i, j) for i in range(len(pair.left_headers)) for j in range(len(pair.right_headers))}
    if not set(scores) <= valid or any(not math.isfinite(v) or not 0 <= v <= 1 for v in scores.values()):
        raise ValueError("Import scorer returned invalid pair scores")
    decisions = []
    for i, header in enumerate(pair.left_headers):
        ranked = sorted(((j, float(v)) for (a, j), v in scores.items() if a == i), key=lambda item: (-item[1], item[0]))
        selected = ranked[0] if ranked and (threshold is None or ranked[0][1] >= threshold) else None
        decisions.append({"source": header, "target": pair.right_headers[selected[0]] if selected else None,
            "score": selected[1] if selected else None,
            "candidates": [{"target": pair.right_headers[j], "score": v} for j, v in ranked],
            "reason": "native-top-proposal" if selected else "abstained"})
    used = set()
    for i in sorted(range(len(decisions)), key=lambda i: (-(decisions[i]["score"] or 0), i)):
        item = decisions[i]
        if item["target"] is None: continue
        if item["target"] in used:
            item["target"] = None; item["reason"] = "target-collision-abstained"
        else:
            used.add(item["target"])
    return decisions


def propose_import(source_path, *, schema_path, reference_path, output, method="docify-profile", resources=None, sample_rows=20):
    """Opt-in real application entry point; never approves mappings or writes DB."""
    from .benchmark_support import read_json, write_json
    from .external_resources import package_identity, verify_resources
    from .models import ReviewPlan
    from .parsers import MAX_BYTES, parse_file
    from .import_runner import BUILTINS
    output = Path(output)
    if output.exists(): raise ValueError("Import proposal output already exists")
    if method not in BUILTINS or type(sample_rows) is not int or not 1 <= sample_rows <= 1000:
        raise ValueError("Invalid import proposal settings")
    dataset = parse_file(Path(source_path).name, Path(source_path).read_bytes(), "source_1")
    reference = parse_file(Path(reference_path).name, Path(reference_path).read_bytes(), "reference")
    schema = TargetSchema.model_validate(read_json(schema_path))
    pair, entries, _ = pair_input("interactive-import", dataset, reference, schema, sample_rows)
    base = RULE_METHOD if method.startswith("docify-") else COMA_METHOD
    if base == COMA_METHOD:
        if resources is None: raise ValueError("Valentine proposals need prepared --resources")
        verify_resources(resources); package_identity()
    scores = raw_scores(pair, entries, schema, base, resources=resources)
    refined = method == "docify-profile" or method.endswith("-profile")
    diagnostics = []
    if refined: scores, diagnostics = profile_refinement(pair, entries, schema, scores)
    decisions = resolve_import_mapping(pair, scores, PROFILE_POLICY["minimum_score"] if refined else .55 if base == RULE_METHOD else None)
    plan = ReviewPlan.model_validate({"schema": schema.model_dump(), "reviewed": False,
        "mappings": [{"dataset_id": dataset.id, "source": d["source"], "target": d["target"], "confirmed": False} for d in decisions]})
    output.mkdir(parents=True, mode=0o700)
    write_json(output/"review-plan.json", plan.model_dump(by_alias=True))
    write_json(output/"suggestions.json", {"method": method, "sample_rows": sample_rows, "decisions": decisions,
        "refinement": diagnostics, "review_required": True, "database_writes": False,
        "note": "Formatting resemblance is evidence, not semantic equivalence or calibrated confidence. Review every mapping."})
