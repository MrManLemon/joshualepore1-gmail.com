import numpy as np
import pandas as pd

from sperandeo.market import dow_confirmation, monetary_backdrop


def nested(points):
    """Insert a small counter-wave inside every leg, so each big turn is an
    intermediate swing made of several minor swings."""
    out = [points[0]]
    for a, b in zip(points[:-1], points[1:]):
        out += [a + 0.55 * (b - a), a + 0.4 * (b - a), b]
    return out


def test_non_confirmation(make_path):
    # both in an uptrend; Industrials makes a new high, Transports fails
    common = [100, 120, 110, 135, 120, 150, 130, 145, 128, 160, 140]
    dji = make_path(nested(common + [175, 150]), legs=6)
    djt = make_path(nested(common + [155, 135]), legs=6)
    chk = dow_confirmation(dji, djt, lookback=3)
    assert chk.industrials.new_high and not chk.transports.new_high
    assert chk.non_confirmation and "bearish" in chk.status


def test_confirmed(make_path):
    p = [100, 120, 110, 135, 120, 150, 130, 145, 128, 160, 140, 175, 150]
    chk = dow_confirmation(make_path(nested(p), legs=6), make_path(nested([x * 2 for x in p]), legs=6), lookback=3)
    assert chk.industrials.new_high and chk.transports.new_high
    assert not chk.non_confirmation


def test_monetary_backdrop():
    idx = pd.date_range("2022-01-01", periods=24, freq="MS")
    fred = pd.DataFrame({"FEDFUNDS": np.linspace(0.1, 5.0, 24), "M2SL": np.linspace(22000, 21000, 24)}, index=idx)
    m = monetary_backdrop(fred)
    assert m.fed_funds_6m_change > 0 and m.m2_yoy < 0
    assert any("tightening" in line for line in m.lines)
    assert any("restrictive" in line for line in m.lines)
