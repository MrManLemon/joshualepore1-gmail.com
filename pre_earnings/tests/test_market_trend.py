from factors.market_trend import MarketTrendFactor
from tests.conftest import FakeYF, make_ctx, trend_prices


def vix(level):
    px = trend_prices(n=300, daily=0.0)
    px[["Close", "Adj Close"]] = level
    return px


def test_bull_market_low_vix_scores_high():
    up = trend_prices(daily=0.002)
    ctx = make_ctx(FakeYF(prices={"SPY": up, "XLK": up, "^VIX": vix(12)}, info={"AAA": {"sector": "Technology"}}))
    r = MarketTrendFactor(ctx).evaluate("AAA")
    assert r.score > 75
    assert "XLK" in r.explanation and "VIX 12.0" in r.explanation


def test_bear_market_high_vix_scores_low():
    dn = trend_prices(daily=-0.002)
    ctx = make_ctx(FakeYF(prices={"SPY": dn, "XLE": dn, "^VIX": vix(35)}, info={"AAA": {"sector": "Energy"}}))
    assert MarketTrendFactor(ctx).evaluate("AAA").score < 25


def test_unknown_sector_still_scores():
    up = trend_prices(daily=0.002)
    ctx = make_ctx(FakeYF(prices={"SPY": up, "^VIX": vix(18)}))
    r = MarketTrendFactor(ctx).evaluate("AAA")
    assert r.available and "sector ETF unknown" in r.explanation


def test_no_market_data_drops():
    ctx = make_ctx(FakeYF())
    assert MarketTrendFactor(ctx).evaluate("AAA").score is None
