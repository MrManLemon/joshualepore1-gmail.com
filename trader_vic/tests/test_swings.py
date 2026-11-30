import numpy as np

from sperandeo.swings import (add_provisional, build_swing_set, confirmed_as_of, find_swings, higher_level, Swing)
from sperandeo.data import synthetic_ohlcv


def test_single_peak(make_path):
    df = make_path([100, 120, 100], legs=10)
    sw = find_swings(df, lookback=5)
    assert [s.kind for s in sw] == ["H"]
    assert sw[0].idx == 10 and sw[0].price == df["High"].iloc[10]
    assert sw[0].confirmed_idx == 15


def test_alternating_zigzag(make_path):
    df = make_path([100, 110, 104, 115, 108, 120, 112], legs=8)
    sw = find_swings(df, lookback=3)
    kinds = [s.kind for s in sw]
    assert all(a != b for a, b in zip(kinds, kinds[1:]))
    assert [round(s.price - (0.2 if s.is_high else -0.2)) for s in sw] == [110, 104, 115, 108, 120]


def test_lookback_is_configurable(make_path):
    df = make_path([100, 104, 102, 106, 103, 110, 100], legs=[4, 2, 4, 2, 8, 10])
    assert len(find_swings(df, 2)) > len(find_swings(df, 6))


def test_same_kind_keeps_more_extreme():
    from sperandeo.swings import _alternate
    import pandas as pd
    d = pd.Timestamp("2020-01-01")
    out = _alternate([Swing(1, d, 10, "H", 3), Swing(5, d, 12, "H", 7), Swing(8, d, 5, "L", 10)])
    assert [(s.idx, s.kind) for s in out] == [(5, "H"), (8, "L")]


def test_higher_level_picks_major_turns(make_path):
    # three minor up-waves inside one bigger up-move, then a bigger down-move
    pts = [100, 110, 105, 118, 112, 125, 100, 108, 95, 102, 90, 110]
    df = make_path(pts, legs=8)
    minor = find_swings(df, 3)
    inter = higher_level(minor, 1)
    highs = [round(s.price) for s in inter if s.is_high]
    assert 125 in highs and 110 not in highs


def test_provisional_extends_trend(make_path):
    df = make_path([100, 110, 105, 112, 118], legs=[10, 6, 6, 10])
    sw = find_swings(df, 3)
    out = add_provisional(df, sw)
    assert out[-1].provisional or out[-2].provisional
    highs = [s for s in out if s.is_high]
    assert highs[-1].price == df["High"].max()


def test_no_lookahead():
    df = synthetic_ohlcv(600, seed=3)
    full = find_swings(df, 5)
    t = 400
    trunc = find_swings(df.iloc[: t + 1], 5)
    known = [(s.idx, s.kind) for s in confirmed_as_of(full, t)]
    # everything the full history says was confirmed by t is found on truncated data
    got = {(s.idx, s.kind) for s in trunc}
    assert set(known[:-1]) <= got


def test_swing_set_levels_nest():
    df = synthetic_ohlcv(1200, seed=5)
    ss = build_swing_set(df)
    minor_idx = {s.idx for s in ss.minor if not s.provisional}
    assert {s.idx for s in ss.intermediate if not s.provisional} <= minor_idx
    assert len(ss.primary) <= len(ss.intermediate) <= len(ss.minor)
