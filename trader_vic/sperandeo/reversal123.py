"""Rule 4 - The 1-2-3 trend reversal rule.

For an uptrend (mirror for a downtrend):

1. The trendline is broken (a close through the Sperandeo trendline).
2. The trend fails to make a new high on the retest: after the break, a minor
   swing high forms *below* the trend's highest high.  A 2B top at the high
   also satisfies condition 2 (the book treats it as a failed test).
3. Price closes below the prior minor swing low (the reaction low that came
   before the failed retest; if there has been no retest yet, the first
   reaction low after the high).

The result reports how many of the three are met (0/3 to 3/3) with dates.
Conditions are evaluated independently so a partial picture is still useful,
but the explanation notes when they did not occur in the textbook order.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .swings import Swing
from .trendline import Trendline


@dataclass
class Condition:
    number: int
    name: str
    met: bool
    date: pd.Timestamp | None = None
    detail: str = ""


@dataclass
class Reversal123:
    trend: str                     # trend being tested: "up" or "down"
    conditions: list[Condition] = field(default_factory=list)
    retest_swing: Swing | None = None
    reference_swing: Swing | None = None   # the minor swing for condition 3
    in_order: bool = True

    @property
    def count(self) -> int:
        return sum(c.met for c in self.conditions)

    @property
    def confirmed(self) -> bool:
        return self.count == 3

    @property
    def signal(self) -> str:
        """Direction the reversal points to."""
        return "bearish" if self.trend == "up" else "bullish"

    def headline(self) -> str:
        return f"1-2-3 {self.signal} reversal of the {self.trend}trend: {self.count}/3 conditions met"

    def explain(self) -> list[str]:
        lines = [self.headline()]
        for c in self.conditions:
            mark = "x" if c.met else " "
            when = f" on {c.date:%Y-%m-%d}" if c.date is not None else ""
            lines.append(f"  [{mark}] ({c.number}) {c.name}{when}: {c.detail}")
        if self.count >= 2 and not self.in_order:
            lines.append("  Note: the conditions did not occur in 1-2-3 order.")
        return lines


def evaluate_123(
    df: pd.DataFrame,
    trendline: Trendline | None,
    minor_swings: list[Swing],
    two_b_extreme_idx: set[int] | None = None,
    use_close: bool = True,
) -> Reversal123 | None:
    if trendline is None:
        return None
    up = trendline.direction == "up"
    res = Reversal123(trend=trendline.direction)
    close = df["Close"].to_numpy(dtype=float)
    px = close if use_close else (df["Low"] if up else df["High"]).to_numpy(dtype=float)
    idx = df.index
    n = len(df)
    h = trendline.extreme_idx
    hp = trendline.extreme_price
    word_hi = "high" if up else "low"

    # (1) trendline break
    c1 = Condition(1, "Trendline broken", trendline.broken)
    if trendline.broken:
        c1.date = trendline.break_date
        c1.detail = (f"close {trendline.break_close:.2f} {'below' if up else 'above'} the line "
                     f"({float(trendline.value_at(trendline.break_idx)):.2f})")
    else:
        c1.detail = f"line now at {float(trendline.value_at(n - 1)):.2f} vs close {close[-1]:.2f}"
    res.conditions.append(c1)

    # (2) failed test of the extreme
    after = trendline.break_idx if trendline.broken else h
    same_kind = [s for s in minor_swings if s.is_high == up and not s.provisional]
    retests = [s for s in same_kind if s.idx > max(h, after)
               and ((s.price < hp) if up else (s.price > hp))]
    c2 = Condition(2, f"Failed to make a new {word_hi} on the retest", False)
    if two_b_extreme_idx and h in two_b_extreme_idx:
        c2.met, c2.date = True, idx[h]
        c2.detail = f"2B {'top' if up else 'bottom'} at the {hp:.2f} extreme counts as the failed test"
    elif retests:
        rt = retests[0]
        res.retest_swing = rt
        c2.met, c2.date = True, rt.date
        c2.detail = f"rally to {rt.price:.2f} stalled {'below' if up else 'above'} the {hp:.2f} {word_hi}"
    else:
        prov = [s for s in minor_swings if s.provisional and s.is_high == up and s.idx > max(h, after)]
        c2.detail = (f"retest in progress (so far {prov[0].price:.2f} vs {hp:.2f}), not yet a confirmed swing"
                     if prov else f"no confirmed retest swing since the {hp:.2f} {word_hi}")
    res.conditions.append(c2)

    # (3) close beyond the prior minor swing on the other side
    opp = [s for s in minor_swings if s.is_high != up and not s.provisional]
    ref: Swing | None = None
    if res.retest_swing is not None:
        before = [s for s in opp if h < s.idx < res.retest_swing.idx]
        ref = before[-1] if before else None
    if ref is None:
        post = [s for s in opp if s.idx > h]
        pre = [s for s in opp if s.idx < h]
        ref = post[0] if post else (pre[-1] if pre else None)
    c3 = Condition(3, f"Price went past the prior minor swing {'low' if up else 'high'}", False)
    if ref is not None:
        res.reference_swing = ref
        start = max(ref.idx, res.retest_swing.idx if res.retest_swing else ref.idx) + 1
        seg = px[start:]
        hits = np.flatnonzero(seg < ref.price) if up else np.flatnonzero(seg > ref.price)
        if hits.size:
            j = start + int(hits[0])
            c3.met, c3.date = True, idx[j]
            c3.detail = f"{'close' if use_close else 'price'} {px[j]:.2f} went past the {ref.price:.2f} swing of {ref.date:%Y-%m-%d}"
        else:
            c3.detail = f"watch {ref.price:.2f} (minor swing of {ref.date:%Y-%m-%d}); last close {close[-1]:.2f}"
    else:
        c3.detail = "no reference minor swing found"
    res.conditions.append(c3)

    dates = [c.date for c in res.conditions if c.met]
    res.in_order = dates == sorted(dates)
    return res
