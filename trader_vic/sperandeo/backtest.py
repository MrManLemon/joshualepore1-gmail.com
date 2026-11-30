"""Walk-forward backtest of the reversal signals with vectorbt.

Signals are generated bar by bar from data available at that bar only:

* 2B events use swings that were confirmed before the breakout, and fire on
  the bar whose close completes the pattern.
* The 1-2-3 is re-evaluated on ``df.iloc[:t+1]`` at each step (every
  ``step`` bars), so it sees only confirmed swings and past closes.

Long entries: bullish 1-2-3 reaching 3/3, or a 2B bottom at a trend extreme.
Exits: the opposite signal, or a stop just beyond the swing that invalidates
the setup (passed to vectorbt as a per-trade ``sl_stop``).
Optional: require the 200-day MA to confirm (price above it for longs).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .pattern2b import find_2b
from .reversal123 import evaluate_123
from .swings import build_swing_set
from .trend import classify_trend
from .trendline import sperandeo_trendline


@dataclass
class Signals:
    long_entry: pd.Series
    short_entry: pd.Series
    long_stop: pd.Series    # fractional stop distance for a long entered that bar
    short_stop: pd.Series
    reasons: pd.Series


def generate_signals(df: pd.DataFrame, lookback: int = 5, level: str = "intermediate", n_bars: int = 3,
                     warmup: int = 250, step: int = 1, use_2b: bool = True, use_123: bool = True) -> Signals:
    n = len(df)
    close = df["Close"].to_numpy(dtype=float)
    le = np.zeros(n, bool)
    se = np.zeros(n, bool)
    lstop = np.full(n, np.nan)
    sstop = np.full(n, np.nan)
    why = np.array([""] * n, dtype=object)

    def mark(t: int, bullish: bool, inval: float, reason: str) -> None:
        dist = (close[t] - inval) / close[t] if bullish else (inval - close[t]) / close[t]
        if dist <= 0:
            return
        if bullish:
            le[t], lstop[t] = True, dist
        else:
            se[t], sstop[t] = True, dist
        if reason not in why[t].split("; "):
            why[t] = (why[t] + "; " if why[t] else "") + reason

    if use_2b:
        ss = build_swing_set(df, lookback)
        events, _ = find_2b(df, ss.minor, n_bars)
        for e in events:
            if e.at_extreme and e.reversal_idx >= warmup:
                mark(e.reversal_idx, e.kind == "bottom", e.extreme_price, f"2B {e.kind}")

    if use_123:
        prev_key = None
        for t in range(warmup, n, step):
            sub = df.iloc[: t + 1]
            ss = build_swing_set(sub, lookback)
            st = classify_trend(ss.level(level), level)
            if st.direction not in ("up", "down") or st.start is None:
                continue
            tl = sperandeo_trendline(sub, st.direction, st.start.idx, ss.minor)
            r = evaluate_123(sub, tl, ss.minor)
            if r is None or not r.confirmed:
                continue
            key = (r.trend, tl.extreme_idx)
            c3 = r.conditions[2].date
            # fire once per reversal, and only on the bar condition 3 completed
            if key == prev_key or sub.index.get_loc(c3) < t - step + 1:
                prev_key = key
                continue
            prev_key = key
            inval = r.retest_swing.price if r.retest_swing is not None else tl.extreme_price
            mark(t, r.signal == "bullish", inval, f"1-2-3 {r.signal}")

    idx = df.index
    return Signals(pd.Series(le, idx), pd.Series(se, idx), pd.Series(lstop, idx), pd.Series(sstop, idx),
                   pd.Series(why, idx))


def run_backtest(df: pd.DataFrame, signals: Signals, ma_filter: bool = False, allow_short: bool = False,
                 init_cash: float = 100_000.0, fees: float = 0.0005):
    import vectorbt as vbt

    close = df["Close"]
    le, se = signals.long_entry.copy(), signals.short_entry.copy()
    if ma_filter:
        ma = close.rolling(200).mean()
        le &= close > ma
        se &= close < ma
    stop = signals.long_stop.where(le, signals.short_stop.where(se))
    kw = dict(init_cash=init_cash, fees=fees, sl_stop=stop.fillna(np.inf), freq="1D")
    if allow_short:
        pf = vbt.Portfolio.from_signals(close, entries=le, exits=se, short_entries=se, short_exits=le, **kw)
    else:
        pf = vbt.Portfolio.from_signals(close, entries=le, exits=se, **kw)
    return pf


def summarize(pf, close: pd.Series) -> dict:
    trades = pf.trades
    n = int(trades.count())
    return {
        "total_return": float(pf.total_return()),
        "buy_and_hold": float(close.iloc[-1] / close.iloc[0] - 1),
        "trades": n,
        "win_rate": float(trades.win_rate()) if n else float("nan"),
        "profit_factor": float(trades.profit_factor()) if n else float("nan"),
        "max_drawdown": float(pf.max_drawdown()),
        "sharpe": float(pf.sharpe_ratio()),
    }
