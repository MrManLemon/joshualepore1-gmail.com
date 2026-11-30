"""Rule 5 - The 2B pattern.

2B top: price trades above a prior swing high and then, within ``n_bars``
bars (the breakout bar counts as bar 1), *closes* back below that swing high.
2B bottom is the mirror image.  It is reported as a *possible* reversal, and
we say whether it happened at a trend extreme (the breakout made the highest
high / lowest low of the trailing ``extreme_lookback`` bars).

Only swings that were already confirmed when the breakout happened are used,
so the events are free of look-ahead and can be used by the backtester.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .swings import Swing


@dataclass(frozen=True)
class TwoB:
    kind: str                  # "top" or "bottom"
    swing: Swing               # the prior swing that was penetrated
    breakout_idx: int
    extreme_idx: int           # bar with the furthest penetration
    extreme_price: float
    reversal_idx: int          # bar whose close went back through the swing
    reversal_close: float
    at_extreme: bool
    tested_level: str = "minor"
    index: pd.Index | None = None

    @property
    def date(self) -> pd.Timestamp:
        return self.index[self.reversal_idx]

    @property
    def signal(self) -> str:
        return "bearish" if self.kind == "top" else "bullish"

    def explain(self) -> str:
        d = self.index
        side = "above" if self.kind == "top" else "below"
        back = "below" if self.kind == "top" else "above"
        s = (f"2B {self.kind} ({self.signal}): price went {side} the {self.tested_level} swing "
             f"{'high' if self.kind == 'top' else 'low'} {self.swing.price:.2f} of {self.swing.date:%Y-%m-%d} "
             f"on {d[self.breakout_idx]:%Y-%m-%d} (to {self.extreme_price:.2f}), then closed back {back} it at "
             f"{self.reversal_close:.2f} on {d[self.reversal_idx]:%Y-%m-%d}, "
             f"{self.reversal_idx - self.breakout_idx + 1} bar(s) after the breakout.")
        s += (" It came at a trend extreme, so it is a possible reversal."
              if self.at_extreme else " It was NOT at a trend extreme, so it carries less weight.")
        return s


@dataclass(frozen=True)
class TwoBWatch:
    """A breakout still inside its N-bar window: a 2B is possible but not done."""
    kind: str
    swing: Swing
    breakout_idx: int
    bars_left: int

    def explain(self, index: pd.Index) -> str:
        side = "above the swing high" if self.kind == "top" else "below the swing low"
        return (f"2B {self.kind} watch: price is {side} {self.swing.price:.2f} ({self.swing.date:%Y-%m-%d}) since "
                f"{index[self.breakout_idx]:%Y-%m-%d}; a close back through it in the next {self.bars_left} bar(s) "
                f"would complete a 2B {self.kind}.")


def find_2b(
    df: pd.DataFrame,
    swings: list[Swing],
    n_bars: int = 3,
    extreme_lookback: int = 63,
    higher_level_idx: set[int] | None = None,
) -> tuple[list[TwoB], list[TwoBWatch]]:
    if n_bars < 1:
        raise ValueError("n_bars must be >= 1")
    high = df["High"].to_numpy(dtype=float)
    low = df["Low"].to_numpy(dtype=float)
    close = df["Close"].to_numpy(dtype=float)
    n = len(df)
    events: dict[tuple[str, int], TwoB] = {}
    watches: dict[tuple[str, int], TwoBWatch] = {}
    higher_level_idx = higher_level_idx or set()

    for s in swings:
        if s.provisional:
            continue
        top = s.is_high
        ext = high if top else low
        beyond = (ext[s.idx + 1:] > s.price) if top else (ext[s.idx + 1:] < s.price)
        hits = np.flatnonzero(beyond)
        if not hits.size:
            continue
        t = s.idx + 1 + int(hits[0])
        if t <= s.confirmed_idx:          # swing not yet knowable at breakout
            continue
        kind = "top" if top else "bottom"
        end = min(t + n_bars, n)
        back = (close[t:end] < s.price) if top else (close[t:end] > s.price)
        rh = np.flatnonzero(back)
        if not rh.size:
            if t + n_bars > n:  # window still open
                w = TwoBWatch(kind, s, t, t + n_bars - n)
                key = (kind, t)
                if key not in watches or (w.swing.price > watches[key].swing.price) == top:
                    watches[key] = w
            continue
        r = t + int(rh[0])
        seg = ext[t:r + 1]
        e = t + (int(np.argmax(seg)) if top else int(np.argmin(seg)))
        lb = max(0, e - extreme_lookback)
        at_ext = bool(ext[e] >= ext[lb:e + 1].max()) if top else bool(ext[e] <= ext[lb:e + 1].min())
        ev = TwoB(kind, s, t, e, float(ext[e]), r, float(close[r]), at_ext,
                  "intermediate" if s.idx in higher_level_idx else "minor", df.index)
        key = (kind, t)
        # several old swings can be taken out on the same bar: keep the most significant
        prev = events.get(key)
        if prev is None or ((s.price > prev.swing.price) if top else (s.price < prev.swing.price)):
            events[key] = ev
    return sorted(events.values(), key=lambda e: e.reversal_idx), list(watches.values())
