import json

import pytest

from sperandeo import Config, analyze
from sperandeo.data import _clean, synthetic_ohlcv
from sperandeo.report import MarketContext, render_json, render_text
from sperandeo.swings import build_swing_set


@pytest.fixture(scope="module")
def df():
    return synthetic_ohlcv(1500, seed=7)


def test_analyze_end_to_end(df):
    spy = synthetic_ohlcv(1500, seed=99)
    a = analyze("TEST", df, Config(), benchmark=("SPY", build_swing_set(spy)))
    assert {r.number for r in a.rules} == {1, 2, 3, 4, 5, 6, 7, 8, 10}
    assert a.headline
    assert set(a.trends) == {"minor", "intermediate", "primary"}
    assert a.bench_ages
    if a.plan is not None:
        assert a.plan.dollar_risk <= a.cfg.account * a.cfg.risk_pct + 1e-6
    text = render_text(a, MarketContext(spy=analyze("SPY", spy)))
    assert "WHERE IT IS" in text and "(9) Market context" in text
    j = json.loads(render_json(a))
    assert j["ticker"] == "TEST" and len(j["rules"]) == 9


@pytest.mark.parametrize("seed", [1, 2, 3, 4, 5])
def test_analyze_many_paths(seed):
    a = analyze("X", synthetic_ohlcv(900, seed=seed), Config(two_b_bars=2, level="minor"))
    assert a.r123 is None or 0 <= a.r123.count <= 3


def test_too_short(make_ohlc):
    with pytest.raises(ValueError):
        analyze("X", make_ohlc([1, 2, 3]))


def test_clean_handles_yfinance_multiindex(df):
    import pandas as pd
    m = df.copy()
    m.columns = pd.MultiIndex.from_product([m.columns, ["AAPL"]])
    out = _clean(m)
    assert list(out.columns) == ["Open", "High", "Low", "Close", "Volume"]


def test_chart(df):
    from sperandeo.charts import build_figure
    fig = build_figure(analyze("T", df), bars=300)
    assert len(fig.data) >= 3


def test_backtest_runs():
    from sperandeo.backtest import generate_signals, run_backtest, summarize
    d = synthetic_ohlcv(700, seed=7)
    sig = generate_signals(d, warmup=250, step=3)
    pf = run_backtest(d, sig, ma_filter=True)
    s = summarize(pf, d["Close"])
    assert s["trades"] >= 0 and "total_return" in s
