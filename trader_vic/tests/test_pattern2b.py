import pytest

from sperandeo.pattern2b import find_2b
from sperandeo.swings import find_swings


def _with_bars(make_ohlc, closes, highs=None, lows=None):
    df = make_ohlc(closes)
    for i, h in (highs or {}).items():
        df.iloc[i, df.columns.get_loc("High")] = h
    for i, lo in (lows or {}).items():
        df.iloc[i, df.columns.get_loc("Low")] = lo
    return df


BASE = [100, 102, 104, 106, 108, 110, 108, 106, 104, 102, 100, 101, 103, 105, 107, 109]


def test_2b_top_same_bar(make_ohlc):
    # swing high 110.2 at bar 5; bar 16 spikes to 112 but closes 109.5
    closes = BASE + [109.5, 107, 105, 103]
    df = _with_bars(make_ohlc, closes, highs={16: 112.0})
    ev, watch = find_2b(df, find_swings(df, 3), n_bars=3)
    tops = [e for e in ev if e.kind == "top"]
    assert len(tops) == 1
    e = tops[0]
    assert e.breakout_idx == 16 and e.reversal_idx == 16 and e.extreme_price == 112.0
    assert e.at_extreme and e.signal == "bearish"
    assert "2B top" in e.explain()


def test_window_is_configurable(make_ohlc):
    # breaks out and holds above for 3 closes, closes back on the 4th bar
    closes = BASE + [111, 112, 111, 109, 106, 104]
    df = make_ohlc(closes)
    sw = find_swings(df, 3)
    assert not [e for e in find_2b(df, sw, n_bars=3)[0] if e.kind == "top"]
    tops = [e for e in find_2b(df, sw, n_bars=4)[0] if e.kind == "top"]
    assert len(tops) == 1 and tops[0].reversal_idx == 19


def test_breakout_that_holds_is_not_2b(make_ohlc):
    closes = BASE + [111, 113, 115, 117, 119, 121]
    df = make_ohlc(closes)
    assert not [e for e in find_2b(df, find_swings(df, 3), 3)[0] if e.kind == "top"]


def test_2b_bottom(make_ohlc):
    closes = [110, 108, 106, 104, 102, 100, 102, 104, 106, 108, 110, 109, 107, 105, 103, 101, 100.5, 102, 104, 106]
    df = _with_bars(make_ohlc, closes, lows={16: 98.0})
    ev, _ = find_2b(df, find_swings(df, 3), 3)
    bottoms = [e for e in ev if e.kind == "bottom"]
    assert len(bottoms) == 1 and bottoms[0].signal == "bullish"


def test_watch_when_window_open(make_ohlc):
    closes = BASE + [111]
    df = make_ohlc(closes)
    ev, watch = find_2b(df, find_swings(df, 3), 3)
    assert any(w.kind == "top" and w.bars_left == 2 for w in watch)


def test_not_at_extreme(make_ohlc):
    # an old, higher high exists inside the lookback, so a 2B of a lower swing is not at the extreme
    closes = [100, 104, 108, 112, 116, 120, 116, 112, 108, 104, 100, 102, 104, 106, 108, 110, 108, 106, 104,
              102, 104, 106, 108, 109.8, 108, 106]
    df = _with_bars(make_ohlc, closes, highs={23: 111.0})
    ev, _ = find_2b(df, find_swings(df, 3), 3, extreme_lookback=63)
    tops = [e for e in ev if e.kind == "top"]
    assert tops and not tops[-1].at_extreme


def test_bad_window():
    import pandas as pd
    with pytest.raises(ValueError):
        find_2b(pd.DataFrame({"High": [], "Low": [], "Close": []}), [], n_bars=0)
