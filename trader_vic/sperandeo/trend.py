"""Rule 2 - Trend classification (Dow Theory as Sperandeo uses it).

* Uptrend   = higher highs AND higher lows.
* Downtrend = lower highs AND lower lows.
* A trend stays in force until it is definitely reversed; a single failed
  higher high (or higher low) only *weakens* it.

The same classifier runs on the minor, intermediate and primary swing lists.

Secondary corrections are intermediate legs that run against the primary
trend.  They are measured as a % retracement of the prior with-trend swing,
and the "normal" 1/3 - 2/3 zone is flagged.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

import numpy as np
import pandas as pd

from .swings import Swing

Direction = Literal["up", "down", "sideways"]


@dataclass(frozen=True)
class Leg:
    start: Swing
    end: Swing

    @property
    def direction(self) -> Direction:
        return "up" if self.end.is_high else "down"

    @property
    def bars(self) -> int:
        return self.end.idx - self.start.idx

    @property
    def change(self) -> float:
        return self.end.price - self.start.price

    @property
    def pct(self) -> float:
        return self.end.price / self.start.price - 1.0

    @property
    def provisional(self) -> bool:
        return self.start.provisional or self.end.provisional


def legs_from_swings(swings: list[Swing]) -> list[Leg]:
    return [Leg(a, b) for a, b in zip(swings[:-1], swings[1:])]


@dataclass
class TrendState:
    level: str
    direction: Direction
    start: Swing | None = None          # extreme where the current trend began
    established: Swing | None = None    # swing that confirmed it (HH+HL / LH+LL)
    last_high: Swing | None = None
    prev_high: Swing | None = None
    last_low: Swing | None = None
    prev_low: Swing | None = None
    weakening: bool = False
    reason: str = ""
    history: list[tuple[int, Direction]] = field(default_factory=list)  # (swing idx, direction)

    def describe(self) -> str:
        return f"{self.level.capitalize()} trend: {self.direction.upper()}" + (" (weakening)" if self.weakening else "")


def classify_trend(swings: list[Swing], level: str = "minor") -> TrendState:
    """Walk the swings in order and track the Dow-theory trend."""
    state = TrendState(level=level, direction="sideways", reason="not enough swings to define a trend")
    highs: list[Swing] = []
    lows: list[Swing] = []
    for s in swings:
        (highs if s.is_high else lows).append(s)
        if len(highs) < 2 or len(lows) < 2:
            continue
        h1, h0 = highs[-1], highs[-2]
        l1, l0 = lows[-1], lows[-2]
        hh, hl = h1.price > h0.price, l1.price > l0.price
        lh, ll = h1.price < h0.price, l1.price < l0.price
        new_dir: Direction = state.direction
        if hh and hl:
            new_dir = "up"
        elif lh and ll:
            new_dir = "down"
        if new_dir != state.direction:
            # trend starts at the extreme price since the previous trend began
            since = state.start.idx if state.start else 0
            if new_dir == "up":
                cands = [x for x in lows if x.idx >= since] or lows
                state.start = min(cands, key=lambda x: x.price)
            else:
                cands = [x for x in highs if x.idx >= since] or highs
                state.start = max(cands, key=lambda x: x.price)
            state.established = s
            state.direction = new_dir
        state.history.append((s.idx, state.direction))
        state.last_high, state.prev_high, state.last_low, state.prev_low = h1, h0, l1, l0
        if state.direction == "up":
            state.weakening = not (hh and hl)
        elif state.direction == "down":
            state.weakening = not (lh and ll)
        else:
            state.weakening = False

    s = state
    if s.last_high is not None and s.direction != "sideways":
        rel = lambda a, b, up, dn: up if a.price > b.price else (dn if a.price < b.price else "equal")  # noqa: E731
        hs = rel(s.last_high, s.prev_high, "higher high", "lower high")
        ls = rel(s.last_low, s.prev_low, "higher low", "lower low")
        s.reason = (
            f"Last high {s.last_high.price:.2f} ({s.last_high.date:%Y-%m-%d}) is a {hs} vs {s.prev_high.price:.2f}; "
            f"last low {s.last_low.price:.2f} ({s.last_low.date:%Y-%m-%d}) is a {ls} vs {s.prev_low.price:.2f}. "
            f"{s.direction.capitalize()}trend in force since the "
            f"{s.start.price:.2f} {'low' if s.direction == 'up' else 'high'} of {s.start.date:%Y-%m-%d}"
            + ("; not every swing confirms it, so it is weakening." if s.weakening else ".")
        )
        if any(x.provisional for x in (s.last_high, s.last_low)):
            s.reason += " (Uses the provisional, not-yet-confirmed latest swing.)"
    elif s.last_high is not None:
        s.reason = "Highs and lows have not lined up as HH+HL or LH+LL yet: no defined trend."
    return state


def trend_series(state: TrendState, index: pd.Index) -> pd.Series:
    """Per-bar trend direction implied by a :class:`TrendState` history."""
    out = pd.Series(np.nan, index=index, dtype=object)
    for idx, d in state.history:
        out.iloc[idx] = d
    return out.ffill().fillna("sideways")


# --------------------------------------------------------------------------
# Secondary corrections
# --------------------------------------------------------------------------

def retracement_zone(r: float) -> str:
    if r < 1 / 3:
        return "shallow (<1/3)"
    if r <= 2 / 3:
        return "normal (1/3-2/3)"
    if r < 1:
        return "deep (>2/3)"
    return "full (>=100%: prior swing erased, the larger trend itself is in question)"


@dataclass(frozen=True)
class Correction:
    prior: Leg          # with-trend leg being retraced
    leg: Leg            # counter-trend leg
    retracement: float  # fraction of the prior leg given back

    @property
    def zone(self) -> str:
        return retracement_zone(self.retracement)

    @property
    def in_normal_zone(self) -> bool:
        return 1 / 3 <= self.retracement <= 2 / 3


def secondary_corrections(inter_swings: list[Swing], primary_dir: pd.Series) -> list[Correction]:
    """Intermediate legs that run against the primary trend in force when they
    started, with their retracement of the preceding with-trend leg."""
    legs = legs_from_swings(inter_swings)
    out: list[Correction] = []
    for prior, leg in zip(legs[:-1], legs[1:]):
        pdir = primary_dir.iloc[leg.start.idx]
        if pdir == "sideways" or leg.direction == pdir or prior.direction != pdir:
            continue
        if prior.change == 0:
            continue
        out.append(Correction(prior, leg, abs(leg.change) / abs(prior.change)))
    return out
