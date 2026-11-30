import numpy as np
import pandas as pd
import pytest

from core.indicators import rsi_wilder
from factors.rsi import RSIFactor, rsi_to_score


def test_oversold_is_bullish():
    assert rsi_to_score(20) > 70
    assert rsi_to_score(30) == pytest.approx(70)


def test_overbought_is_bearish():
    assert rsi_to_score(80) < 30
    assert rsi_to_score(70) == pytest.approx(30)


def test_midpoint_is_neutral():
    assert rsi_to_score(50) == pytest.approx(50)


def test_extremes_bounded():
    assert rsi_to_score(0) == pytest.approx(100)
    assert rsi_to_score(100) == pytest.approx(0)


def test_momentum_mode_inverts():
    assert rsi_to_score(20, mode="momentum") == pytest.approx(100 - rsi_to_score(20))


def test_custom_bands():
    assert rsi_to_score(25, oversold=20, overbought=80) < 70
    assert rsi_to_score(18, oversold=20, overbought=80) > 70


def test_invalid_bands_raise():
    with pytest.raises(ValueError):
        rsi_to_score(50, oversold=70, overbought=30)


def test_config_driven_factor(cfg):
    cfg = {**cfg, "factors": {**cfg["factors"], "rsi": {"period": 14, "oversold": 30, "overbought": 70, "mode": "momentum"}}}
    s, expl = RSIFactor(config=cfg).score({"rsi": 80.0, "period": 14})
    assert s > 70 and "momentum" in expl


def test_missing_rsi(cfg):
    assert RSIFactor(config=cfg).score(None)[0] is None


def test_rsi_computation_edges():
    up = pd.Series(np.arange(1, 60, dtype=float))
    flat = pd.Series([5.0] * 60)
    down = pd.Series(np.arange(60, 1, -1, dtype=float))
    assert rsi_wilder(up).iloc[-1] == 100
    assert rsi_wilder(flat).iloc[-1] == 50
    assert rsi_wilder(down).iloc[-1] == 0
    assert np.isnan(rsi_wilder(up).iloc[5])  # not enough data yet
