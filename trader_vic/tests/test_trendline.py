import numpy as np

from sperandeo.swings import find_swings
from sperandeo.trendline import sperandeo_trendline


def _no_low_below(df, tl):
    lo = df["Low"].to_numpy()
    idx = np.arange(tl.a_idx + 1, tl.b_idx)
    return not np.any(lo[idx] < tl.value_at(idx) - 1e-9)


def test_uptrend_line_anchors(make_path):
    df = make_path([100, 115, 108, 125, 118, 135, 129, 145], legs=8)
    sw = find_swings(df, 3)
    tl = sperandeo_trendline(df, "up", 0, sw)
    assert tl.a_price == df["Low"].min()
    lows_before_high = [s for s in sw if not s.is_high and s.idx < tl.extreme_idx]
    assert tl.b_idx in [s.idx for s in lows_before_high]
    assert tl.method == "minor swing"
    assert _no_low_below(df, tl)
    assert not tl.broken


def test_skips_minor_low_that_cuts_through_prices(make_path):
    # the highest minor low (128) would put the line above the 112 low in between
    df = make_path([100, 130, 112, 140, 128, 150], legs=[10, 4, 10, 4, 6])
    sw = find_swings(df, 2)
    tl = sperandeo_trendline(df, "up", 0, sw)
    assert _no_low_below(df, tl)
    assert tl.b_price < 128


def test_break_on_close(make_path):
    df = make_path([100, 115, 108, 125, 118, 135, 110], legs=8)
    sw = find_swings(df, 3)
    tl = sperandeo_trendline(df, "up", 0, sw)
    assert tl.broken
    i = tl.break_idx
    assert df["Close"].iloc[i] < tl.value_at(i)
    assert all(df["Close"].iloc[j] >= tl.value_at(j) for j in range(tl.b_idx + 1, i))
    assert "BROKEN" in tl.explain()


def test_downtrend_mirror(make_path):
    df = make_path([150, 135, 142, 125, 132, 115, 140], legs=8)
    sw = find_swings(df, 3)
    tl = sperandeo_trendline(df, "down", 0, sw)
    assert tl.direction == "down" and tl.a_price == df["High"].max()
    assert tl.extreme_price == df["Low"].min()
    hi = df["High"].to_numpy()
    idx = np.arange(tl.a_idx + 1, tl.b_idx)
    assert not np.any(hi[idx] > tl.value_at(idx) + 1e-9)
    assert tl.broken and df["Close"].iloc[tl.break_idx] > tl.value_at(tl.break_idx)
