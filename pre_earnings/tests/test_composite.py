import pytest

from core.composite import compute_composite, recommend
from factors.base import FactorResult

TH = {"buy": 65, "hold": 45}


def R(key, score):
    return FactorResult(key, key, score, "x")


def test_equal_weights_average():
    res = [R("a", 80), R("b", 60)]
    c = compute_composite(res, {"a": 1, "b": 1}, TH)
    assert c.score == pytest.approx(70) and c.recommendation == "BUY"


def test_missing_factor_dropped_and_renormalized():
    res = [R("a", 80), R("b", None), R("c", 40)]
    c = compute_composite(res, {"a": 0.125, "b": 0.125, "c": 0.125}, TH)
    assert c.score == pytest.approx(60)
    assert c.dropped == ["b"]
    assert any("Dropped" in f for f in c.flags)
    rows = {r.key: r for r in c.rows}
    assert rows["a"].effective_weight == pytest.approx(0.5) and rows["b"].effective_weight == 0
    assert sum(r.contribution for r in c.rows) == pytest.approx(c.score)


def test_thresholds():
    assert recommend(65, TH) == "BUY"
    assert recommend(64.99, TH) == "HOLD"
    assert recommend(45, TH) == "HOLD"
    assert recommend(44.9, TH) == "AVOID"


def test_all_missing():
    c = compute_composite([R("a", None)], {"a": 1}, TH)
    assert c.score is None and c.recommendation == "INSUFFICIENT DATA"


def test_min_factors():
    c = compute_composite([R("a", 90), R("b", None)], {"a": 1, "b": 1}, TH, min_factors=2)
    assert c.recommendation == "INSUFFICIENT DATA" and c.score == pytest.approx(90)


def test_zero_weight_factor_ignored():
    c = compute_composite([R("a", 90), R("b", 10)], {"a": 1, "b": 0}, TH)
    assert c.score == pytest.approx(90) and c.dropped == []
