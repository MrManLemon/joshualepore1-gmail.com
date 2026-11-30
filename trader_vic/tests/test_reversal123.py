from sperandeo.reversal123 import evaluate_123
from sperandeo.swings import add_provisional, find_swings
from sperandeo.trendline import sperandeo_trendline


def _run(df, direction="up", lb=3):
    sw = add_provisional(df, find_swings(df, lb))
    tl = sperandeo_trendline(df, direction, 0, sw)
    return evaluate_123(df, tl, sw)


def test_textbook_top_is_3_of_3(make_path):
    # uptrend, peak 140, break down to 122 (reaction low), lower high 132, then down through 122
    df = make_path([100, 115, 108, 128, 120, 140, 122, 132, 110, 112], legs=8)
    r = _run(df)
    assert r.trend == "up" and r.signal == "bearish"
    assert r.count == 3 and r.confirmed and r.in_order
    d1, d2, d3 = (c.date for c in r.conditions)
    assert d1 <= d2 <= d3
    assert round(r.retest_swing.price) == 132
    assert round(r.reference_swing.price) == 122


def test_intact_uptrend_is_0_of_3(make_path):
    df = make_path([100, 115, 108, 128, 120, 140, 134, 150], legs=8)
    r = _run(df)
    assert r.count == 0


def test_break_only_is_1_of_3(make_path):
    # a steep line gets broken by a sideways drift but no lower high / lower low yet
    df = make_path([100, 112, 108, 124, 120, 136, 133, 135, 134], legs=[8, 4, 8, 4, 8, 6, 6, 6])
    r = _run(df)
    assert r.conditions[0].met
    assert not r.conditions[2].met


def test_downtrend_bottom(make_path):
    df = make_path([150, 135, 142, 122, 130, 110, 128, 118, 140, 138], legs=8)
    r = _run(df, "down")
    assert r.signal == "bullish" and r.count == 3


def test_none_without_trendline(make_path):
    df = make_path([100, 110], legs=10)
    assert evaluate_123(df, None, []) is None
