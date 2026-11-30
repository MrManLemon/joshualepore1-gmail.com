import numpy as np

from sperandeo.fourday import counter_run_lengths, four_day_rule
from sperandeo.swings import add_provisional, find_swings, higher_level


def test_counter_runs():
    c = np.array([1, 2, 3, 2.5, 2.4, 2.3, 2.2, 2.5])
    assert list(counter_run_lengths(c, "up")) == [0, 0, 0, 1, 2, 3, 4, 0]
    assert list(counter_run_lengths(c, "down"))[:3] == [0, 1, 2]


def _swings(df):
    m = find_swings(df, 2)
    return add_provisional(df, higher_level(m, 1) or m)


def test_fires_after_long_leg(make_path):
    # a 40-bar advance in small waves, then 4 straight lower closes
    pts = [100, 106, 104, 110, 108, 114, 112, 118, 116, 124, 120]
    df = make_path(pts, legs=[5, 2, 5, 2, 5, 2, 5, 2, 8, 4])
    sw = add_provisional(df, find_swings(df, 2))
    sig = four_day_rule(df, sw, run=4, min_leg_bars=6)
    assert sig and sig[-1].trend == "up" and sig[-1].run == 4
    assert "Four-day rule" in sig[-1].explain()


def test_ignores_short_leg(make_path):
    df = make_path([100, 104, 98], legs=[3, 6])
    sw = add_provisional(df, find_swings(df, 1))
    assert four_day_rule(df, sw, run=4, min_leg_bars=20) == []


def test_three_days_is_not_enough(make_path):
    # a dip first so the advance has a confirmed starting swing low
    df = make_path([110, 100, 130, 127], legs=[5, 30, 3])
    sw = add_provisional(df, find_swings(df, 2))
    assert four_day_rule(df, sw, run=4, min_leg_bars=10) == []
    df2 = make_path([110, 100, 130, 126], legs=[5, 30, 4])
    sw2 = add_provisional(df2, find_swings(df2, 2))
    assert len(four_day_rule(df2, sw2, run=4, min_leg_bars=10)) == 1
