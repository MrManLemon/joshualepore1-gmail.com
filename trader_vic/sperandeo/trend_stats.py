"""Rule 8 - Trend-age statistics.

Sperandeo's point is that trends, like people, have life expectancies: you
can only judge how "old" a move is against the distribution of moves that
came before it.  For every trend level we collect the completed up and down
swings (legs between confirmed pivots) from the stock's own history, then
place the current, still-running swing in that distribution.

* ``age_pctile``   - % of past same-direction swings that were shorter.
* ``size_pctile``  - % of past same-direction swings that moved less.
* ``p_longer``     - odds the swing lasts longer than it already has
                     (share of past swings that outlived the current age).
* ``median_more_bars`` - of past swings that reached this age, the median
                     number of extra bars they went on to run.
* ``survivor_median_pct`` - the median total size of those same swings.

Percentiles from fewer than ``MIN_SAMPLE`` past swings are reported but
labelled as insufficient history.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from .swings import Swing
from .trend import Leg, legs_from_swings

MIN_SAMPLE = 5


@dataclass
class LegDistribution:
    level: str
    direction: str
    bars: np.ndarray
    pct: np.ndarray      # absolute % move (0.12 = 12%)

    @property
    def count(self) -> int:
        return int(self.bars.size)

    def quantiles(self, q=(0.25, 0.5, 0.75, 0.9)) -> dict[str, dict[float, float]]:
        if not self.count:
            return {"bars": {}, "pct": {}}
        return {"bars": {x: float(np.quantile(self.bars, x)) for x in q},
                "pct": {x: float(np.quantile(self.pct, x)) for x in q}}

    def median_bars(self) -> float | None:
        return float(np.median(self.bars)) if self.count else None

    def median_pct(self) -> float | None:
        return float(np.median(self.pct)) if self.count else None


def leg_distributions(swings: list[Swing], level: str) -> dict[str, LegDistribution]:
    legs = [lg for lg in legs_from_swings(swings) if not lg.provisional]
    out = {}
    for d in ("up", "down"):
        sel = [lg for lg in legs if lg.direction == d]
        out[d] = LegDistribution(level, d, np.array([lg.bars for lg in sel], dtype=float),
                                 np.array([abs(lg.pct) for lg in sel], dtype=float))
    return out


def current_leg(swings: list[Swing]) -> Leg | None:
    """The swing still in progress: from the last confirmed pivot to the
    extreme reached since (the first provisional swing)."""
    for k in range(len(swings) - 1, 0, -1):
        if not swings[k - 1].provisional:
            return Leg(swings[k - 1], swings[k]) if swings[k].provisional else None
    return None


def _pctile(hist: np.ndarray, x: float) -> float | None:
    if not hist.size:
        return None
    return float((hist < x).mean() * 100)


@dataclass
class TrendAge:
    level: str
    direction: str
    start_date: object
    bars: int                     # bars from the start pivot to the last bar
    pct: float                    # abs % from start pivot to the extreme so far
    n_hist: int
    age_pctile: float | None
    size_pctile: float | None
    p_longer: float | None
    p_bigger: float | None
    median_bars: float | None
    median_pct: float | None
    median_more_bars: float | None
    survivor_median_pct: float | None
    benchmark: str | None = None

    def stage(self) -> str:
        p = self.age_pctile
        if p is None:
            return "unknown (no history)"
        if self.n_hist < MIN_SAMPLE:
            return f"insufficient history ({self.n_hist} past swings)"
        if p < 33:
            return "young"
        if p < 67:
            return "middle-aged"
        if p < 90:
            return "mature"
        return "old (top decile)"

    def explain(self) -> str:
        if self.n_hist == 0:
            return f"{self.level} {self.direction} swing: {self.bars} bars, {self.pct:.1%}; no completed history to compare."
        vs = f" vs {self.benchmark}'s history" if self.benchmark else ""
        s = (f"{self.level.capitalize()} {self.direction} swing since {self.start_date:%Y-%m-%d}: "
             f"{self.bars} bars, {self.pct:.1%}. Older than {self.age_pctile:.0f}% and bigger than "
             f"{self.size_pctile:.0f}% of {self.n_hist} past {self.direction} swings{vs} "
             f"(median {self.median_bars:.0f} bars / {self.median_pct:.1%}) -> {self.stage()}. "
             f"Odds it runs longer: {self.p_longer:.0%}")
        if self.median_more_bars is not None:
            s += (f"; past swings that got this old ran a median {self.median_more_bars:.0f} more bars "
                  f"and ended {self.survivor_median_pct:.1%} in total")
        return s + "."


def trend_age(swings: list[Swing], dist: dict[str, LegDistribution], level: str,
              benchmark: str | None = None, last_idx: int | None = None) -> TrendAge | None:
    leg = current_leg(swings)
    if leg is None:
        return None
    d = dist[leg.direction]
    end = last_idx if last_idx is not None else leg.end.idx
    bars = max(end - leg.start.idx, leg.bars)
    pct = abs(leg.pct)
    more_b = surv_p = None
    if d.count:
        surv = d.bars >= bars
        if surv.any():
            more_b = float(np.median(d.bars[surv] - bars))
            surv_p = float(np.median(d.pct[surv]))
    return TrendAge(
        level=level, direction=leg.direction, start_date=leg.start.date, bars=int(bars), pct=pct,
        n_hist=d.count, age_pctile=_pctile(d.bars, bars), size_pctile=_pctile(d.pct, pct),
        p_longer=float((d.bars > bars).mean()) if d.count else None,
        p_bigger=float((d.pct > pct).mean()) if d.count else None,
        median_bars=d.median_bars(), median_pct=d.median_pct(),
        median_more_bars=more_b, survivor_median_pct=surv_p, benchmark=benchmark,
    )
