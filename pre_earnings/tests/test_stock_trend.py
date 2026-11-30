from factors.stock_trend import StockTrendFactor
from tests.conftest import FakeYF, make_ctx, trend_prices


def run(px):
    ctx = make_ctx(FakeYF(prices={"AAA": px}))
    return StockTrendFactor(ctx).evaluate("AAA")


def test_uptrend_scores_high():
    r = run(trend_prices(daily=0.003))
    assert r.score > 75
    assert "above 20d/50d/200d" in r.explanation


def test_downtrend_scores_low():
    r = run(trend_prices(daily=-0.003))
    assert r.score < 25
    assert "below" in r.explanation


def test_flat_is_neutral():
    r = run(trend_prices(daily=0.0))
    assert 45 <= r.score <= 55


def test_short_history_skips_200d_and_flags():
    r = run(trend_prices(n=120, daily=0.002))
    assert r.available
    assert "200d" not in r.explanation
    assert any("200" in f for f in r.flags)


def test_missing_prices_drops_factor():
    r = run(None)
    assert r.score is None and "missing data" in r.flags


def test_score_none_input(cfg):
    assert StockTrendFactor(config=cfg).score(None)[0] is None
