"""Optional, read-only comparison of explicitly supplied layout cost evidence.

This is separate from the frozen school-workload benchmark planner. No timings
are invented, production data is never reorganized, and frequencies alone do
not select a layout.
"""
from __future__ import annotations

import math
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictFloat, model_validator

OPERATIONS = ("lookup", "parent_read", "related_read", "summary", "update", "insert")
DOCUMENT_BUDGET = int(16 * 1024 * 1024 * .8)
MAX_CHILDREN = 10_000
LAYOUT_LABELS = {"references": "Separate collections", "embed-main": "Embed related records in the main document",
                 "embed-related": "Embed main records in the related document"}


class CostModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LayoutCandidate(CostModel):
    layout: Literal["references", "embed-main", "embed-related"]
    operation_ms: dict[str, StrictFloat] = Field(default_factory=dict)
    evidence: Literal["estimate", "measurement"] = "estimate"
    document_bytes: int | None = Field(default=None, strict=True, ge=1, le=1024**3)
    maximum_children: int | None = Field(default=None, strict=True, ge=0, le=10**9)
    storage_bytes: int | None = Field(default=None, strict=True, ge=0, le=10**15)

    @model_validator(mode="after")
    def valid_costs(self):
        if set(self.operation_ms) - set(OPERATIONS) or any(not math.isfinite(v) or not 0 <= v <= 3_600_000 for v in self.operation_ms.values()):
            raise ValueError("Supply finite, nonnegative milliseconds for the named operations")
        return self


class DesignAdviceRequest(CostModel):
    weights: dict[str, StrictFloat]
    candidates: list[LayoutCandidate] = Field(min_length=1, max_length=3)
    equivalent_operations_confirmed: StrictBool = False

    @model_validator(mode="after")
    def valid_workload(self):
        if set(self.weights) != set(OPERATIONS) or any(not math.isfinite(v) or not 0 <= v <= 1_000_000 for v in self.weights.values()) or not sum(self.weights.values()):
            raise ValueError("Supply nonnegative frequencies for all six operations, with a positive total")
        if len({c.layout for c in self.candidates}) != len(self.candidates):
            raise ValueError("Each candidate layout may appear only once")
        return self


def advise(request: DesignAdviceRequest):
    rows = []
    for candidate in request.candidates:
        reasons = []
        eligible = True
        if candidate.document_bytes is None:
            eligible = None
            reasons.append("Supply a projected maximum document size, including growth.")
        elif candidate.document_bytes >= DOCUMENT_BUDGET:
            eligible = False
            reasons.append("Projected document size exceeds the conservative 80% BSON-size budget.")
        if candidate.layout != "references":
            if candidate.maximum_children is None:
                if eligible is not False:
                    eligible = None
                reasons.append("Supply the projected maximum related-record count, including growth.")
            elif candidate.maximum_children > MAX_CHILDREN:
                eligible = False
                reasons.append("Projected related-record count exceeds the 10,000-child policy.")
        missing = [q for q in OPERATIONS if request.weights[q] > 0 and q not in candidate.operation_ms]
        if missing:
            reasons.append("Costs are missing for operations with nonzero frequency.")
        cost = None if missing else sum(request.weights[q] * candidate.operation_ms.get(q, 0.) for q in OPERATIONS) / sum(request.weights.values())
        contributions = {q: request.weights[q] * candidate.operation_ms.get(q, 0.) / sum(request.weights.values()) for q in OPERATIONS} if cost is not None else {}
        rows.append({"layout": candidate.layout, "label": LAYOUT_LABELS[candidate.layout], "eligible": eligible,
                     "weighted_ms": cost, "contributions_ms": contributions, "missing_costs": missing,
                     "evidence": candidate.evidence, "storage_bytes": candidate.storage_bytes,
                     "reasons": reasons or ["Within the declared document and relationship budgets."]})
    uncertain = any(r["eligible"] is None or r["eligible"] is True and r["weighted_ms"] is None for r in rows)
    valid = [r for r in rows if r["eligible"] is True and r["weighted_ms"] is not None]
    best = min((r["weighted_ms"] for r in valid), default=None)
    winners = [r["layout"] for r in valid if math.isclose(r["weighted_ms"], best, rel_tol=1e-9, abs_tol=1e-9)] if best is not None else []
    ready = request.equivalent_operations_confirmed and not uncertain and bool(valid)
    return {"status": "compared" if ready else "needs_evidence", "candidates": rows,
            "preferred": winners if ready else [], "writes_performed": False,
            "note": "Comparison uses only your supplied equivalent-operation costs and projected sizes. It is not a measured optimizer result and does not change schemas, indexes, mappings or stored data. Storage is reported separately, not included in the latency score.",
            "document_budget_bytes": DOCUMENT_BUDGET, "maximum_children_policy": MAX_CHILDREN,
            "scope": "Lowest supplied weighted cost among the eligible candidates you included; omitted designs and future workload changes remain outside the comparison."}
