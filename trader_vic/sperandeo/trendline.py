"""Rule 3 - The Sperandeo trendline.

Uptrend: draw the line from the lowest low of the trend up to the highest
minor swing low that precedes the highest high, so that the line does not pass
through any price between the two points.  A downtrend is the mirror image
(highest high down to the lowest minor swing high before the lowest low).

Two practical guards are added, both implied by the book's construction:

* the line must also not have been closed through between the second anchor
  and the highest high (otherwise the trend was already broken before it
  peaked, and a lower minor low is the correct anchor);
* if no minor swing low satisfies the rules, the tangent from the lowest low
  to the bar lows (the shallowest valid line) is used and the explanation says
  so.

A trendline break is a *close* through the line after the second anchor.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .swings import Swing

EPS = 1e-9


@dataclass
class Trendline:
    direction: str            # "up" or "down"
    a_idx: int
    a_price: float
    b_idx: int
    b_price: float
    extreme_idx: int          # highest high (up) / lowest low (down)
    extreme_price: float
    method: str               # "minor swing" or "tangent fallback"
    index: pd.Index
    break_idx: int | None = None
    break_close: float | None = None

    @property
    def slope(self) -> float:
        return (self.b_price - self.a_price) / (self.b_idx - self.a_idx)

    def value_at(self, i: int | np.ndarray) -> float | np.ndarray:
        return self.a_price + self.slope * (np.asarray(i) - self.a_idx)

    @property
    def a_date(self) -> pd.Timestamp:
        return self.index[self.a_idx]

    @property
    def b_date(self) -> pd.Timestamp:
        return self.index[self.b_idx]

    @property
    def extreme_date(self) -> pd.Timestamp:
        return self.index[self.extreme_idx]

    @property
    def broken(self) -> bool:
        return self.break_idx is not None

    @property
    def break_date(self) -> pd.Timestamp | None:
        return None if self.break_idx is None else self.index[self.break_idx]

    def explain(self) -> str:
        lo_hi = ("low", "minor low", "highest high") if self.direction == "up" else ("high", "minor high", "lowest low")
        s = (
            f"{self.direction.capitalize()}trend line from the {lo_hi[0]} {self.a_price:.2f} ({self.a_date:%Y-%m-%d}) "
            f"through the {lo_hi[1]} {self.b_price:.2f} ({self.b_date:%Y-%m-%d}), before the {lo_hi[2]} "
            f"{self.extreme_price:.2f} ({self.extreme_date:%Y-%m-%d})"
        )
        if self.method != "minor swing":
            s += " [no minor swing fit the rules, so the tangent to the bar extremes was used]"
        if self.broken:
            s += f". BROKEN: closed at {self.break_close:.2f} through the line on {self.break_date:%Y-%m-%d}."
        else:
            s += ". Not broken."
        return s


def _uptrend_line(low: np.ndarray, high: np.ndarray, close: np.ndarray, start: int,
                  minor_low_idx: list[int]) -> tuple[int, int, int, str] | None:
    n = len(close)
    if start >= n - 2:
        return None
    h = start + int(np.argmax(high[start:]))
    seg = low[start:h + 1]
    # latest bar at the lowest low, so an equal low right after it can't sit under the line
    a = start + int(np.flatnonzero(seg == seg.min())[-1])
    if h - a < 2:
        return None

    def valid(b: int) -> bool:
        slope = (low[b] - low[a]) / (b - a)
        between = np.arange(a + 1, b)
        if between.size and np.any(low[between] < low[a] + slope * (between - a) - EPS):
            return False
        after = np.arange(b + 1, h + 1)
        if after.size and np.any(close[after] < low[a] + slope * (after - a) - EPS):
            return False
        return True

    cands = sorted((i for i in minor_low_idx if a < i < h), key=lambda i: low[i], reverse=True)
    for b in cands:
        if valid(b):
            return a, b, h, "minor swing"
    # tangent fallback: shallowest line from A to any bar low before the high
    idx = np.arange(a + 1, h)
    if idx.size == 0:
        return None
    slopes = (low[idx] - low[a]) / (idx - a)
    b = int(idx[np.argmin(slopes)])
    return a, b, h, "tangent fallback"


def sperandeo_trendline(df: pd.DataFrame, direction: str, start_idx: int,
                        minor_swings: list[Swing]) -> Trendline | None:
    """Build the trendline for the trend that began at ``start_idx``."""
    if direction not in ("up", "down"):
        return None
    hi = df["High"].to_numpy(dtype=float)
    lo = df["Low"].to_numpy(dtype=float)
    cl = df["Close"].to_numpy(dtype=float)
    if direction == "up":
        L, H, C = lo, hi, cl
        piv = [s.idx for s in minor_swings if not s.is_high]
    else:  # mirror: a downtrend is an uptrend in negated prices
        L, H, C = -hi, -lo, -cl
        piv = [s.idx for s in minor_swings if s.is_high]
    res = _uptrend_line(L, H, C, start_idx, piv)
    if res is None:
        return None
    a, b, h, method = res
    sign = 1.0 if direction == "up" else -1.0
    tl = Trendline(direction, a, sign * L[a], b, sign * L[b], h, sign * H[h], method, df.index)
    after = np.arange(b + 1, len(cl))
    if after.size:
        line = tl.value_at(after)
        through = cl[after] < line - EPS if direction == "up" else cl[after] > line + EPS
        hits = np.flatnonzero(through)
        if hits.size:
            tl.break_idx = int(after[hits[0]])
            tl.break_close = float(cl[tl.break_idx])
    return tl
