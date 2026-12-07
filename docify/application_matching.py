"""Reviewed application adapter for existing, frozen portable matchers.

The research feature files are deliberately unchanged so existing model
checksums remain valid. No fitting, threshold selection or database reads occur.
"""
from __future__ import annotations

import os
from pathlib import Path

from .import_matching import pair_input, raw_scores, resolve_import_mapping
from .measurement_matching import load_measurement_model
from .text_matching import load_text_model

MAX_PAIRS = 25_000
SAMPLE_ROWS = 20


def configured_model():
    path = os.getenv("DOCIFY_MATCHING_MODEL", "").strip()
    if not path:
        raise ValueError("Enhanced matching is not configured. Set DOCIFY_MATCHING_MODEL to a compatible frozen TF-IDF or measurement model, or choose rule-based suggestions.")
    # Only bounded, schema/checksum-validated JSON is accepted. Never unpickle
    # uploaded code or expose the server-side configuration path to the browser.
    try:
        model = load_measurement_model(Path(path))
    except ValueError:
        try:
            model = load_text_model(Path(path))
        except (ValueError, OSError) as error:
            raise ValueError("The configured matching model is invalid or incompatible. Check its checksum and feature version, or choose rule-based suggestions.") from error
    except OSError as error:
        raise ValueError("The configured matching model could not be read. Check the server configuration, or choose rule-based suggestions.") from error
    return model


def enhanced_suggestions(datasets, schema, reference, model):
    if sum(len(d.fields) * len(schema.fields) for d in datasets) > MAX_PAIRS:
        raise ValueError("Enhanced matching supports up to 25,000 candidate pairs per session. Use fewer fields or rule-based suggestions.")
    sample_rows = min(SAMPLE_ROWS, getattr(model.definition, "sample_rows", SAMPLE_ROWS))
    threshold = model.definition.threshold
    # Alias hints are a separate rule feature, not an input to these models.
    target = schema.model_copy(update={"fields": [f.model_copy(update={"aliases": []}) for f in schema.fields]})
    result = []
    for dataset in datasets:
        pair, entries, _ = pair_input(dataset.id, dataset, reference, target, sample_rows)
        scores = raw_scores(pair, entries, target, model.definition.kind, model=model)
        decisions = resolve_import_mapping(pair, scores, threshold)
        for decision in decisions:
            candidates = [{**c, "reason": "Frozen learned score; not a calibrated probability"}
                          for c in decision["candidates"][:3]]
            result.append({"dataset_id": dataset.id, "source": decision["source"],
                           "target": decision["target"], "score": decision["score"] or (candidates[0]["score"] if candidates else 0.),
                           "review_required": True, "confirmed": False,
                           "reason": ("Target already proposed for another source; choose a mapping or skip."
                                      if decision["reason"] == "target-collision-abstained" else
                                      "No eligible proposal; choose a mapping or skip."
                                      if decision["target"] is None else
                                      "Frozen learned proposal; confirm after reviewing the evidence."),
                           "candidates": candidates})
    context = {"method": model.definition.kind, "model_sha256": model.sha256,
               "threshold": threshold, "sample_rows": sample_rows,
               "sample_policy": "first-rows-160-character-cells", "review_required": True,
               "reference_file": reference.file_name,
               "scope": "Column proposals only; relationships and writes require separate review."}
    return result, context
