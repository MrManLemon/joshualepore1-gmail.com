import pandas as pd

from factors.earnings_history import EarningsHistoryFactor
from tests.conftest import FakeYF, make_ctx, make_earnings, make_prices


def q(est, act, react):
    return {"report_date": pd.Timestamp("2024-01-01"), "eps_est": est, "eps_act": act,
            "surprise_pct": (act - est) / abs(est) * 100 if est else float("nan"), "reaction_pct": react}


def F(cfg):
    return EarningsHistoryFactor(config=cfg)


def test_consistent_beats_and_rallies_score_high(cfg):
    s, expl = F(cfg).score({"quarters": [q(1.0, 1.15, 4.0)] * 8})
    assert s > 75
    assert "Beat 8/8" in expl


def test_consistent_misses_and_drops_score_low(cfg):
    s, _ = F(cfg).score({"quarters": [q(1.0, 0.9, -5.0)] * 8})
    assert s < 25


def test_typical_record_is_near_neutral(cfg):
    qs = [q(1.0, 1.03, 0.0)] * 6 + [q(1.0, 0.98, 0.0)] * 2  # 75% beat, ~+1.75% surprise, flat moves
    s, _ = F(cfg).score({"quarters": qs})
    assert 40 < s < 62


def test_missing_data_returns_none(cfg):
    assert F(cfg).score(None)[0] is None
    assert F(cfg).score({"quarters": []})[0] is None


def test_single_quarter_is_insufficient(cfg):
    s, expl = F(cfg).score({"quarters": [q(1.0, 1.2, 3.0)]})
    assert s is None and "Not enough" in expl


def test_zero_estimate_and_huge_surprise_are_handled(cfg):
    qs = [q(0.0, 0.10, 1.0), q(0.01, 1.00, 1.0), q(1.0, 1.1, 1.0)]  # 0 est, then +9900% surprise
    s, _ = F(cfg).score({"quarters": qs})
    assert s is not None and 0 <= s <= 100  # clipped, no crash


def test_missing_reactions_still_scores(cfg):
    qs = [q(1.0, 1.1, float("nan"))] * 4
    s, expl = F(cfg).score({"quarters": qs})
    assert s is not None and "n/a" in expl


def test_get_data_uses_context(cfg):
    px = make_prices()
    ctx = make_ctx(FakeYF(prices={"AAA": px, "SPY": px}, earnings={"AAA": make_earnings(px)}))
    res = EarningsHistoryFactor(ctx).evaluate("AAA")
    assert res.available and res.score > 55
