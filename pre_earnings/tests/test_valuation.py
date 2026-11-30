from factors.valuation import ValuationFactor
from tests.conftest import FakeYF, make_ctx, make_earnings, make_prices


def F(cfg):
    return ValuationFactor(config=cfg)


def test_cheap_vs_history_scores_high(cfg):
    s, expl = F(cfg).score({"pe_now": 12.0, "ttm_eps": 5.0, "pe_hist": [20, 22, 19, 21, 20], "range_pos": 0.5})
    assert s > 60 and "5y median" in expl


def test_expensive_vs_history_scores_low(cfg):
    s, _ = F(cfg).score({"pe_now": 40.0, "ttm_eps": 5.0, "pe_hist": [20, 22, 19, 21, 20], "range_pos": 0.5})
    assert s < 40


def test_negative_pe_uses_configured_score(cfg):
    s, expl = F(cfg).score({"pe_now": None, "ttm_eps": -1.2, "pe_hist": [], "range_pos": 0.5})
    assert s == cfg["factors"]["valuation"]["negative_eps_score"] * 0.35 / 0.55 + 50 * 0.20 / 0.55
    assert "negative trailing EPS" in expl


def test_negative_eps_ignores_forward_pe_vs_history(cfg):
    s, expl = F(cfg).score({"ttm_eps": -1.0, "forward_pe": 15.0, "pe_hist": [20] * 5, "range_pos": None})
    assert s == cfg["factors"]["valuation"]["negative_eps_score"]
    assert "fwd P/E" not in expl


def test_peer_comparison_live_fields(cfg):
    base = {"pe_now": 20.0, "ttm_eps": 5.0, "pe_hist": [20] * 5, "range_pos": 0.5}
    cheap = F(cfg).score({**base, "yahoo_trailing_pe": 15, "peer_trailing_pe": 30, "forward_pe": 12, "peer_forward_pe": 25})[0]
    rich = F(cfg).score({**base, "yahoo_trailing_pe": 45, "peer_trailing_pe": 30, "forward_pe": 40, "peer_forward_pe": 25})[0]
    assert cheap > 50 > rich


def test_range_position(cfg):
    low = F(cfg).score({"range_pos": 0.0})[0]
    high = F(cfg).score({"range_pos": 1.0})[0]
    assert low == 80 and high == 20


def test_all_missing_returns_none(cfg):
    assert F(cfg).score(None)[0] is None
    assert F(cfg).score({"pe_hist": [], "range_pos": None})[0] is None


def test_get_data_historical_skips_live_fields():
    px = make_prices()
    ctx = make_ctx(FakeYF(prices={"AAA": px, "SPY": px}, earnings={"AAA": make_earnings(px)},
                          info={"AAA": {"forwardPE": 10, "trailingPE": 12}}))
    as_of = px.index[-300]
    data = ValuationFactor(ctx).get_data("AAA", as_of)
    assert "forward_pe" not in data and data["pe_now"] > 0 and len(data["pe_hist"]) >= 4
    live = ValuationFactor(ctx).get_data("AAA")
    assert live["forward_pe"] == 10
