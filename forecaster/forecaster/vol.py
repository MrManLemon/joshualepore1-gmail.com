"""Short-horizon volatility estimators.

Each estimator produces a per-bar variance proxy of log returns, which is
smoothed (EWMA or rolling mean) and converted to variance **per second**.
The value at bar t uses bars up to and including t (known at t's close).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .data import gap_mask

LN2 = np.log(2.0)
METHODS = ("close", "parkinson", "gk")


def bar_variance(df: pd.DataFrame, method: str = "gk", interval: str = "1m") -> pd.Series:
    o, h, l, c = (np.log(df[k].astype(float)) for k in ("open", "high", "low", "close"))
    if method == "close":
        r = c.diff()
        r[gap_mask(df, interval)] = np.nan  # no returns across halts/weekends
        v = r ** 2
    elif method == "parkinson":
        v = (h - l) ** 2 / (4 * LN2)
    elif method == "gk":
        v = 0.5 * (h - l) ** 2 - (2 * LN2 - 1) * (c - o) ** 2
        v = v.clip(lower=0)
    else:
        raise ValueError(method)
    return v


def per_second_variance(df: pd.DataFrame, method: str = "gk", halflife_bars: float | None = 30,
                        window_bars: int | None = None, interval: str = "1m") -> pd.Series:
    """EWMA (halflife_bars) or rolling-window (window_bars) mean of per-bar
    variance, divided by bar length in seconds."""
    v = bar_variance(df, method, interval)
    if window_bars:
        s = v.rolling(window_bars, min_periods=max(5, window_bars // 3)).mean()
    else:
        s = v.ewm(halflife=halflife_bars, min_periods=10, ignore_na=True).mean()
    secs = pd.Timedelta(interval.replace("m", "min")).total_seconds()
    return s / secs


def annualized(var_per_sec: float | pd.Series):
    return np.sqrt(var_per_sec * 365 * 24 * 3600)
