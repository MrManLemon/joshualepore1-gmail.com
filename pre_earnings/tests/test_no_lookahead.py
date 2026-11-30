"""The backtest's core guarantee: scores at as_of must not change when FUTURE data changes."""
import numpy as np
import pandas as pd

from factors import PIT, build_factors
from tests.conftest import FakeYF, make_ctx, make_earnings, make_prices


def build_world(seed: int, as_of: pd.Timestamp, perturb_future: bool):
    rng = np.random.default_rng(seed)
    prices = {s: make_prices(seed=i + 1) for i, s in enumerate(["AAA", "BBB", "CCC", "SPY", "XLK", "^VIX"])}
    earnings = {s: make_earnings(prices[s], beat=0.05) for s in ["AAA", "BBB", "CCC"]}
    news = {"AAA": [
        {"headline": f"Acme beats estimates {i}", "summary": "",
         "created_at": (as_of - pd.Timedelta(days=i)).tz_localize("UTC") + pd.Timedelta(hours=14)}
        for i in range(1, 6)
    ]}
    if perturb_future:
        for s, px in prices.items():
            fut = px.index > as_of
            px.loc[fut, ["Open", "High", "Low", "Close", "Adj Close"]] *= rng.uniform(0.2, 5.0, (fut.sum(), 1))
        for s, ev in earnings.items():
            fut = ev["ts"] > as_of
            ev.loc[fut, "eps_act"] = -99.0
        # Same-day news after the 16:00 cutoff and future news must be ignored
        news["AAA"] += [
            {"headline": "Acme fraud bankruptcy plunge", "summary": "",
             "created_at": as_of.tz_localize("America/New_York") + pd.Timedelta(hours=17)},
            {"headline": "Acme fraud bankruptcy plunge 2", "summary": "",
             "created_at": (as_of + pd.Timedelta(days=3)).tz_localize("UTC")},
        ]
    yf = FakeYF(
        prices=prices,
        earnings=earnings,
        info={"AAA": {"sector": "Technology"}},
        industry={"AAA": ["BBB", "CCC"]},
    )
    return make_ctx(yf, news=news)


def scores(ctx, as_of):
    return {f.key: f.evaluate("AAA", as_of).score for f in build_factors(ctx, include_pit=(PIT.FULL, PIT.PARTIAL))}


def test_future_data_cannot_change_historical_scores():
    as_of = make_prices().index[1310]  # 10 sessions after a synthetic report
    clean = scores(build_world(0, as_of, False), as_of)
    dirty = scores(build_world(0, as_of, True), as_of)
    assert all(v is not None for v in clean.values()), clean
    assert clean == dirty


def test_context_filters():
    as_of = make_prices().index[1310]  # 10 sessions after a synthetic report
    ctx = build_world(0, as_of, True)
    assert ctx.prices("AAA", as_of).index.max() <= as_of
    ev = ctx.earnings_events("AAA", as_of)
    assert (ev["day0_date"] <= as_of).all() and (ev["eps_act"] != -99).all()
    cutoff = ctx.as_of_cutoff_utc(as_of)
    items = ctx.news("AAA", cutoff - pd.Timedelta(days=14), cutoff)
    assert all("fraud" not in i["headline"] for i in items)
    assert not ctx.is_live(as_of)


def test_backtest_excludes_current_only_factor():
    ctx = build_world(0, make_prices().index[1310], False)
    keys = [f.key for f in build_factors(ctx, include_pit=(PIT.FULL, PIT.PARTIAL))]
    assert "forward_outlook" not in keys and len(keys) == 7
