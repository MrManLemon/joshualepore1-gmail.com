"""Price indicators. All functions only look backwards (no centred windows)."""
from __future__ import annotations

import numpy as np
import pandas as pd


def sma(close: pd.Series, n: int) -> pd.Series:
    return close.rolling(n, min_periods=n).mean()


def rsi_wilder(close: pd.Series, period: int = 14) -> pd.Series:
    """Wilder's RSI. All-gain windows -> 100, all-loss -> 0, flat -> 50."""
    delta = close.diff()
    gain = delta.clip(lower=0.0)
    loss = -delta.clip(upper=0.0)
    avg_gain = gain.ewm(alpha=1.0 / period, min_periods=period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1.0 / period, min_periods=period, adjust=False).mean()
    with np.errstate(divide="ignore", invalid="ignore"):
        rs = avg_gain / avg_loss
        rsi = 100.0 - 100.0 / (1.0 + rs)
    rsi = rsi.where(avg_loss != 0, 100.0)
    rsi = rsi.where(~((avg_loss == 0) & (avg_gain == 0)), 50.0)
    rsi[avg_gain.isna()] = np.nan
    return rsi


def pct_return(close: pd.Series, days: int) -> float | None:
    """% return over the last `days` sessions, or None if history is too short."""
    if close is None or len(close) <= days:
        return None
    prev = close.iloc[-1 - days]
    if not prev or pd.isna(prev):
        return None
    return float((close.iloc[-1] / prev - 1.0) * 100.0)


def slope_pct(series: pd.Series, lookback: int) -> float | None:
    """% change of a (smoothed) series over `lookback` sessions."""
    s = series.dropna()
    if len(s) <= lookback:
        return None
    prev = s.iloc[-1 - lookback]
    if not prev:
        return None
    return float((s.iloc[-1] / prev - 1.0) * 100.0)
