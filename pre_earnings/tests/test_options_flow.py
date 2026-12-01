import pandas as pd
import pytest

from factors.options_flow import OptionsFlowFactor, event_move_pct, implied_move_pct
from tests.conftest import TODAY, FakeYF, make_ctx, trend_prices


def F(cfg):
    return OptionsFlowFactor(config=cfg)


BASE = {"call_oi": 10000, "put_oi": 8000, "call_premium": 1e6, "put_premium": 7e5,
        "unusual": [], "unusual_call_premium": 0, "unusual_put_premium": 0, "n_unusual_calls": 0, "n_unusual_puts": 0}


def test_bullish_positioning_scores_high(cfg):
    d = {**BASE, "call_volume": 20000, "put_volume": 5000, "put_oi": 4000, "skew": 0.0,
         "unusual": [{"side": "C", "strike": 110.0, "expiry": "2024-07-19", "volume": 5000, "oi": 300, "premium": 2e6}],
         "unusual_call_premium": 2e6, "n_unusual_calls": 1}
    s, expl = F(cfg).score(d)
    assert s > 70
    assert "P/C volume 0.25" in expl and "unusual: 1 call / 0 put" in expl


def test_bearish_positioning_scores_low(cfg):
    d = {**BASE, "call_volume": 4000, "put_volume": 12000, "put_oi": 20000, "skew": 0.12,
         "unusual_put_premium": 3e6, "n_unusual_puts": 2}
    assert F(cfg).score(d)[0] < 30


def test_typical_market_is_near_neutral(cfg):
    d = {**BASE, "call_volume": 10000, "put_volume": 7000, "skew": 0.03}  # P/C 0.7, OI 0.8, normal skew
    s, expl = F(cfg).score(d)
    assert 47 <= s <= 53 and "no unusual strikes" in expl


def test_thin_market_dropped(cfg):
    s, expl = F(cfg).score({**BASE, "call_volume": 50, "put_volume": 20})
    assert s is None and "Thin options market" in expl


def test_missing_returns_none(cfg):
    assert F(cfg).score(None)[0] is None


def test_zero_call_volume_no_crash(cfg):
    s, _ = F(cfg).score({**BASE, "call_volume": 0, "put_volume": 500, "skew": None})
    assert s is not None  # falls back to OI-based signal


def chain(spot, call_mid, put_mid, vol=100, oi=1000, atm=0.30):
    strikes = [spot * k for k in (0.9, 1.0, 1.1)]
    mk = lambda mids: pd.DataFrame({"strike": strikes, "bid": [m * 0.95 for m in mids], "ask": [m * 1.05 for m in mids],  # noqa: E731
                                    "last": mids, "volume": [vol] * 3, "oi": [oi] * 3, "iv": [0.35, atm, 0.27]})
    return {"calls": mk([12, call_mid, 1]), "puts": mk([1, put_mid, 12]), "spot": spot}


def test_implied_move_from_straddle():
    assert implied_move_pct(chain(100.0, 3.0, 2.5), 100.0) == pytest.approx(5.5)
    assert implied_move_pct({"calls": pd.DataFrame(), "puts": pd.DataFrame()}, 100) is None


def test_get_data_live_and_historical():
    px = trend_prices(n=300, daily=0.0)  # flat at 100
    ex1 = (TODAY + pd.Timedelta(days=7)).strftime("%Y-%m-%d")
    ex2 = (TODAY + pd.Timedelta(days=21)).strftime("%Y-%m-%d")
    ts = int(pd.Timestamp(TODAY + pd.Timedelta(days=10), tz="America/New_York").timestamp()) + 16 * 3600 + 300
    yf = FakeYF(prices={"AAA": px, "SPY": px},
                info={"AAA": {"earningsTimestamp": ts, "isEarningsDateEstimate": False}},
                options={"AAA": {ex1: chain(100.0, 2.0, 2.0, vol=400, oi=100), ex2: chain(100.0, 4.0, 3.0, atm=0.50)}})
    ctx = make_ctx(yf)
    f = OptionsFlowFactor(ctx)
    data = f.get_data("AAA")
    assert data["implied_move_expiry"] == ex2  # first expiry after the report
    # jump isolated from term structure: IV 30% before the report, 50% through it
    assert data["implied_move_method"] == "term structure"
    assert data["implied_move_pct"] == pytest.approx(event_move_pct(0.30, 7 / 365, 0.50, 21 / 365))
    assert data["skew"] == pytest.approx(0.35 - 0.27)
    assert data["n_unusual_calls"] == 3 and data["n_unusual_puts"] == 3  # 400 vol vs 100 OI on ex1
    res = f.evaluate("AAA")
    assert res.available and res.details["implied_move_pct"] == pytest.approx(7.65, abs=0.01)
    assert f.get_data("AAA", TODAY - pd.Timedelta(days=30)) is None  # snapshot-only: never historical


def test_event_move_math():
    assert event_move_pct(0.30, 7 / 365, 0.50, 21 / 365) == pytest.approx(7.655, abs=0.01)
    assert event_move_pct(0.40, 7 / 365, 0.30, 21 / 365) is None  # no event premium
    assert event_move_pct(None, 7 / 365, 0.5, 21 / 365) is None
