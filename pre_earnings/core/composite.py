"""Combine factor sub-scores into the composite score and recommendation."""
from __future__ import annotations

from dataclasses import dataclass, field

from factors.base import FactorResult


@dataclass
class FactorRow:
    key: str
    name: str
    score: float | None
    config_weight: float
    effective_weight: float  # after re-normalization over available factors (0 if dropped)
    contribution: float      # score * effective_weight
    explanation: str
    flags: list[str] = field(default_factory=list)


@dataclass
class CompositeResult:
    score: float | None
    recommendation: str
    rows: list[FactorRow]
    dropped: list[str]
    flags: list[str]


def recommend(score: float | None, thresholds: dict) -> str:
    if score is None:
        return "INSUFFICIENT DATA"
    if score >= float(thresholds["buy"]):
        return "BUY"
    if score >= float(thresholds["hold"]):
        return "HOLD"
    return "AVOID"


def compute_composite(
    results: list[FactorResult], weights: dict, thresholds: dict, min_factors: int = 1
) -> CompositeResult:
    avail = [r for r in results if r.available and float(weights.get(r.key, 0) or 0) > 0]
    avail_ids = {id(r) for r in avail}
    total_w = sum(float(weights.get(r.key, 0)) for r in avail)
    rows: list[FactorRow] = []
    dropped: list[str] = []
    composite = 0.0
    for r in results:
        w = float(weights.get(r.key, 0) or 0)
        if id(r) in avail_ids and total_w > 0:
            ew = w / total_w
            contrib = r.score * ew
            composite += contrib
        else:
            ew, contrib = 0.0, 0.0
            if w > 0:
                dropped.append(r.name)
        rows.append(FactorRow(r.key, r.name, r.score, w, ew, contrib, r.explanation, list(r.flags)))

    flags = []
    if dropped:
        flags.append("Dropped (no data), weights re-normalized: " + ", ".join(dropped))
    if not avail:
        return CompositeResult(None, recommend(None, thresholds), rows, dropped, flags + ["No factor had data"])
    score = composite
    rec = recommend(score, thresholds)
    if len(avail) < int(min_factors):
        flags.append(f"Only {len(avail)} factor(s) available (< min_factors={min_factors})")
        rec = "INSUFFICIENT DATA"
    return CompositeResult(score, rec, rows, dropped, flags)
