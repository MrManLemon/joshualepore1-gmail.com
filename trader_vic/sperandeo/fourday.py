"""Rule 6 - The four-day rule.

After a long intermediate move, four consecutive days against the trend
(four lower closes in an uptrend, four higher closes in a downtrend) flag a
*possible* change in the intermediate trend.

"Long" means the intermediate leg, measured from its starting swing to its
extreme, lasted at least ``min_leg_bars`` bars (the analyzer sets this to the
median length of the stock's own past intermediate legs when there is enough
history) and, optionally, moved at least ``min_leg_pct``.
The run must start at the leg's extreme and finish before the next
intermediate swing, i.e. it is the first pushback after the extreme.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .swings import Swing
from .trend import legs_from_swings


@dataclass(frozen=True)
class FourDaySignal:
    trend: str                 # direction of the leg that may be ending
    leg_start: Swing
    leg_end: Swing             # the extreme of the leg
    run_start_idx: int         # first counter-trend day
    run_end_idx: int           # day the run reached ``run`` days
    run: int
    index: pd.Index

    @property
    def date(self) -> pd.Timestamp:
        return self.index[self.run_end_idx]

    @property
    def leg_bars(self) -> int:
        return self.leg_end.idx - self.leg_start.idx

    @property
    def leg_pct(self) -> float:
        return self.leg_end.price / self.leg_start.price - 1

    def explain(self) -> str:
        against = "lower" if self.trend == "up" else "higher"
        return (f"Four-day rule: after a {self.leg_bars}-bar intermediate {self.trend} leg "
                f"({self.leg_pct:+.1%}, {self.leg_start.date:%Y-%m-%d} -> {self.leg_end.date:%Y-%m-%d}), "
                f"{self.run} straight {against} closes ended {self.date:%Y-%m-%d}: possible change in "
                f"the intermediate trend.")


def counter_run_lengths(close: np.ndarray, direction: str) -> np.ndarray:
    """Length of the current streak of closes against ``direction`` at each bar."""
    d = np.diff(close, prepend=np.nan)
    against = d < 0 if direction == "up" else d > 0
    out = np.zeros(len(close), dtype=int)
    for i in range(1, len(close)):
        out[i] = out[i - 1] + 1 if against[i] else 0
    return out


def four_day_rule(
    df: pd.DataFrame,
    inter_swings: list[Swing],
    run: int = 4,
    min_leg_bars: int = 20,
    min_leg_pct: float | None = None,
) -> list[FourDaySignal]:
    close = df["Close"].to_numpy(dtype=float)
    n = len(close)
    streak = {d: counter_run_lengths(close, d) for d in ("up", "down")}
    out: list[FourDaySignal] = []
    legs = legs_from_swings(inter_swings)
    for k, leg in enumerate(legs):
        if leg.bars < min_leg_bars:
            continue
        if min_leg_pct is not None and abs(leg.pct) < min_leg_pct:
            continue
        e = leg.end.idx
        stop = legs[k + 1].end.idx if k + 1 < len(legs) else n - 1
        s = streak[leg.direction]
        # first bar after the extreme where the streak reaches ``run``
        hit = np.flatnonzero(s[e + 1:stop + 1] >= run)
        if not hit.size:
            continue
        j = e + 1 + int(hit[0])
        out.append(FourDaySignal(leg.direction, leg.start, leg.end, j - run + 1, j, run, df.index))
    return out
