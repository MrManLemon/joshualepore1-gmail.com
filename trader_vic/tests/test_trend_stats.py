import pandas as pd

from sperandeo.swings import Swing
from sperandeo.trend_stats import current_leg, leg_distributions, trend_age

D = pd.Timestamp("2020-01-01")


def S(i, p, k, prov=False):
    return Swing(i, D + pd.Timedelta(days=i), p, k, i, prov)


def _hist():
    # up legs of 10, 20, 30, 40 bars (+10% each); down legs of 5 bars
    sw, i, p = [S(0, 100, "L")], 0, 100.0
    for n in (10, 20, 30, 40):
        i += n; p *= 1.10; sw.append(S(i, p, "H"))
        i += 5; p *= 0.95; sw.append(S(i, p, "L"))
    return sw, i, p


def test_distributions():
    sw, _, _ = _hist()
    d = leg_distributions(sw, "minor")
    assert sorted(d["up"].bars.tolist()) == [10, 20, 30, 40]
    assert d["down"].count == 4 and abs(d["down"].pct[0] - 0.05) < 1e-9
    assert d["up"].median_bars() == 25


def test_current_leg_and_percentile():
    sw, i, p = _hist()
    sw = sw + [S(i + 25, p * 1.08, "H", prov=True)]
    leg = current_leg(sw)
    assert leg.direction == "up" and leg.bars == 25
    d = leg_distributions(sw, "minor")
    age = trend_age(sw, d, "minor", last_idx=i + 25)
    assert age.age_pctile == 50.0           # older than the 10 and 20 bar legs
    assert age.p_longer == 0.5
    assert age.median_more_bars == 10       # survivors 30, 40 -> 5, 15 more
    assert age.size_pctile == 0.0           # 8% < every past 10% leg
    assert "insufficient" in age.stage()    # only 4 past swings


def test_no_current_leg_without_provisional():
    sw, _, _ = _hist()
    assert current_leg(sw) is None
