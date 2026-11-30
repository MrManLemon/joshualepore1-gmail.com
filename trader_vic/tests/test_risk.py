import pytest

from sperandeo.risk import MIN_RR, Target, atr, plan_trade, position_size


def test_position_size():
    # 1% of 100k = 1,000 risk; 2.00 per share -> 500 shares
    assert position_size(100_000, 0.01, 50, 48) == 500
    # capped so the position never exceeds the account
    assert position_size(10_000, 0.05, 100, 99.9) == 100
    assert position_size(10_000, 0.01, 100, 100) == 0


def test_long_plan():
    p = plan_trade("long", "test", 100, 95, "swing low", [Target(130, "next high"), Target(120, "stat")],
                   account=100_000, risk_pct=0.01, buffer=1)
    assert p.stop == 94 and p.risk_per_share == 6
    assert p.target.price == 130 and p.rr == pytest.approx(5.0)
    assert p.rr_ok and p.shares == 166
    assert p.dollar_risk <= 1000


def test_rr_flag_under_3():
    p = plan_trade("short", "test", 100, 104, "swing high", [Target(94, "next low")])
    assert p.stop == 104 and p.rr == pytest.approx(1.5) and not p.rr_ok
    assert any("under 3:1" in w for w in p.warnings)
    assert "BELOW" in "\n".join(p.explain())


def test_target_on_wrong_side_is_dropped():
    p = plan_trade("long", "t", 100, 95, "x", [Target(90, "below"), Target(120, "above")])
    assert p.target.price == 120 and p.alt_targets == []


def test_void_when_through_stop():
    p = plan_trade("long", "t", 100, 101, "x", [Target(120, "y")])
    assert p.shares == 0 and p.warnings


def test_atr(make_ohlc):
    df = make_ohlc([10, 11, 12, 13], spread=0.5)
    assert atr(df, 3) > 0
    assert MIN_RR == 3
