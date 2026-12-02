"""Section 3 candidate technical features, computed on 1m / 5m / 15m bars.

Every feature is made scale-free by dividing by the baseline's own volatility
estimate, so the same weights mean the same thing in calm and wild markets
and across assets.

No look-ahead: a 5m bar labelled L covers [L, L+5m) and is only usable at
t >= L+5m. Features are indexed by the time they become available, and
decision rows join them with an as-of merge (last available value <= t).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .data import resample

TIMEFRAMES = ("1m", "5m", "15m")
GROUPS = {
    "vwap": ["vwap_dist"],
    "ema": ["ema9_slope", "ema21_slope", "ema_spread"],
    "rsi": ["rsi14"],
    "atr": ["atr_ratio"],
    "bollinger": ["bb_pctb", "bb_width"],
    "momentum": ["mom1", "mom3", "mom5", "mom15"],
}


def _ema(x: pd.Series, n: int) -> pd.Series:
    return x.ewm(span=n, adjust=False, min_periods=n).mean()


def _rsi(c: pd.Series, n: int = 14) -> pd.Series:
    d = c.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False, min_periods=n).mean()
    rs = up / dn.replace(0, np.nan)
    return 100 - 100 / (1 + rs)


def bar_features(df: pd.DataFrame, interval: str) -> pd.DataFrame:
    """Raw features for one timeframe, indexed by availability time."""
    o, h, l, c, v = (df[k].astype(float) for k in ("open", "high", "low", "close", "volume"))
    lc = np.log(c)
    r = lc.diff()
    # per-bar return sd for normalisation (EWMA, ~20 bars)
    sd = np.sqrt((r ** 2).ewm(halflife=20, min_periods=10).mean())
    f = pd.DataFrame(index=df.index)

    # VWAP over the last 20 bars (rolling, so it works for 24/7 crypto and futures alike)
    tp = (h + l + c) / 3
    vw = (tp * v).rolling(20, min_periods=10).sum() / v.rolling(20, min_periods=10).sum().replace(0, np.nan)
    f["vwap_dist"] = (lc - np.log(vw)) / sd

    e9, e21 = _ema(c, 9), _ema(c, 21)
    f["ema9_slope"] = np.log(e9).diff() / sd
    f["ema21_slope"] = np.log(e21).diff() / sd
    f["ema_spread"] = (np.log(e9) - np.log(e21)) / sd

    f["rsi14"] = (_rsi(c) - 50) / 50

    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    atr = tr.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    f["atr_ratio"] = np.log((atr / c) / sd)   # range-based vs close-based vol

    ma, sdc = c.rolling(20, min_periods=20).mean(), c.rolling(20, min_periods=20).std()
    f["bb_pctb"] = (c - (ma - 2 * sdc)) / (4 * sdc) - 0.5
    f["bb_width"] = np.log((4 * sdc / ma) / sd)

    for n in (1, 3, 5, 15):
        f[f"mom{n}"] = (lc - lc.shift(n)) / (sd * np.sqrt(n))

    step = pd.Timedelta(interval.replace("m", "min"))
    f.index = f.index + step          # available when the bar closes
    f = f.replace([np.inf, -np.inf], np.nan)
    return f.add_suffix(f"_{interval}")


def all_features(df1m: pd.DataFrame) -> pd.DataFrame:
    """Features for every timeframe, on a common availability-time index."""
    frames = []
    for tf in TIMEFRAMES:
        d = df1m if tf == "1m" else resample(df1m, tf)
        frames.append(bar_features(d, tf))
    for f in frames:
        f.index = f.index.astype("datetime64[ns, UTC]")
    out = frames[0]
    for f in frames[1:]:
        out = pd.merge_asof(out.sort_index(), f.sort_index(), left_index=True, right_index=True, direction="backward")
    return out


def columns_for(groups: list[str]) -> list[str]:
    return [f"{name}_{tf}" for g in groups for name in GROUPS[g] for tf in TIMEFRAMES]


def attach(samples: pd.DataFrame, feats: pd.DataFrame) -> pd.DataFrame:
    """As-of join features onto decision rows; decision time t = B + k min."""
    s = samples.copy()
    s["t"] = (s["B"] + pd.to_timedelta(s["k"], unit="min")).astype("datetime64[ns, UTC]")
    s = s.sort_values("t")
    feats = feats.sort_index()
    feats.index = feats.index.astype("datetime64[ns, UTC]")
    j = pd.merge_asof(s, feats, left_on="t", right_index=True, direction="backward")
    return j.sort_index()
