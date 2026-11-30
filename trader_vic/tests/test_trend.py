import pandas as pd

from sperandeo.swings import Swing, find_swings
from sperandeo.trend import (classify_trend, legs_from_swings, retracement_zone, secondary_corrections, Leg)

D = pd.Timestamp("2020-01-01")


def S(i, p, k):
    return Swing(i, D + pd.Timedelta(days=i), p, k, i)


def test_uptrend(make_path):
    df = make_path([100, 110, 104, 115, 108, 120, 112, 125, 118], legs=8)
    st = classify_trend(find_swings(df, 3))
    assert st.direction == "up" and not st.weakening
    lows = [s.price for s in find_swings(df, 3) if not s.is_high]
    assert st.start.price == min(lows)
    assert "higher high" in st.reason


def test_downtrend(make_path):
    df = make_path([130, 120, 126, 112, 118, 104, 110, 96, 100], legs=8)
    st = classify_trend(find_swings(df, 3))
    assert st.direction == "down"


def test_weakening_then_reversal():
    sw = [S(0, 100, "L"), S(5, 110, "H"), S(10, 104, "L"), S(15, 115, "H"), S(20, 106, "L"), S(25, 113, "H")]
    st = classify_trend(sw)
    assert st.direction == "up" and st.weakening          # lower high, but low still higher
    st2 = classify_trend(sw + [S(30, 102, "L")])           # lower low too -> downtrend
    assert st2.direction == "down"
    assert st2.start.price == 115


def test_sideways_when_unclear():
    sw = [S(0, 100, "L"), S(5, 110, "H"), S(10, 100, "L"), S(15, 110, "H")]
    assert classify_trend(sw).direction == "sideways"


def test_legs():
    sw = [S(0, 100, "L"), S(5, 110, "H"), S(9, 99, "L")]
    legs = legs_from_swings(sw)
    assert [l.direction for l in legs] == ["up", "down"]
    assert legs[0].bars == 5 and abs(legs[0].pct - 0.10) < 1e-12


def test_retracement_zones():
    assert retracement_zone(0.2).startswith("shallow")
    assert retracement_zone(0.5).startswith("normal")
    assert retracement_zone(0.8).startswith("deep")
    assert retracement_zone(1.1).startswith("full")


def test_secondary_corrections():
    # primary up; intermediate legs 100->130 (up), 130->115 (down: 50%), 115->140, 140->135 (20%)
    sw = [S(0, 100, "L"), S(10, 130, "H"), S(20, 115, "L"), S(30, 140, "H"), S(40, 135, "L")]
    pdir = pd.Series("up", index=range(50))
    cs = secondary_corrections(sw, pdir)
    assert [round(c.retracement, 2) for c in cs] == [0.5, 0.2]
    assert cs[0].in_normal_zone and not cs[1].in_normal_zone
