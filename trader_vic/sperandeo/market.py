"""Rule 9 - Market context.

* The full trend analysis is run on SPY by the analyzer (same code path).
* Dow Theory confirmation: the Industrials (^DJI) and Transports (^DJT) must
  confirm each other.  A new intermediate high (or low) in one average that
  is not matched by the other is a non-confirmation.
* Optional monetary backdrop from FRED: Fed funds rate and M2 trend.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from .swings import Swing, build_swing_set
from .trend import classify_trend


@dataclass
class AverageState:
    name: str
    primary: str
    intermediate: str
    last_high: Swing | None
    prev_high: Swing | None
    last_low: Swing | None
    prev_low: Swing | None

    @property
    def new_high(self) -> bool:
        return bool(self.last_high and self.prev_high and self.last_high.price > self.prev_high.price)

    @property
    def new_low(self) -> bool:
        return bool(self.last_low and self.prev_low and self.last_low.price < self.prev_low.price)


def average_state(name: str, df: pd.DataFrame, lookback: int = 5) -> AverageState:
    ss = build_swing_set(df, lookback)
    it = classify_trend(ss.intermediate, "intermediate")
    pr = classify_trend(ss.primary, "primary")
    return AverageState(name, pr.direction, it.direction, it.last_high, it.prev_high, it.last_low, it.prev_low)


@dataclass
class DowCheck:
    industrials: AverageState
    transports: AverageState
    status: str                      # "confirmed bull", "confirmed bear", "non-confirmation", "mixed"
    lines: list[str] = field(default_factory=list)

    @property
    def non_confirmation(self) -> bool:
        return self.status.startswith("non-confirmation")


def dow_confirmation(dji: pd.DataFrame, djt: pd.DataFrame, lookback: int = 5) -> DowCheck:
    a = average_state("Industrials", dji, lookback)
    b = average_state("Transports", djt, lookback)
    L = []
    for s in (a, b):
        hh = "higher" if s.new_high else "lower/equal"
        ll = "lower" if s.new_low else "higher/equal"
        L.append(f"{s.name}: primary {s.primary}, intermediate {s.intermediate}; latest intermediate high is "
                 f"{hh} ({s.last_high.price:.0f} vs {s.prev_high.price:.0f}), latest low is {ll} "
                 f"({s.last_low.price:.0f} vs {s.prev_low.price:.0f})" if s.last_high and s.prev_high and s.last_low and s.prev_low
                 else f"{s.name}: primary {s.primary}, intermediate {s.intermediate} (not enough swings)")
    if a.new_high != b.new_high:
        leader = a if a.new_high else b
        lag = b if a.new_high else a
        status = "non-confirmation (bearish)"
        L.append(f"NON-CONFIRMATION: the {leader.name} made a new intermediate high but the {lag.name} did not. "
                 "Dow Theory treats an unconfirmed high as a warning that the advance is suspect.")
    elif a.new_low != b.new_low:
        leader = a if a.new_low else b
        lag = b if a.new_low else a
        status = "non-confirmation (bullish)"
        L.append(f"NON-CONFIRMATION: the {leader.name} made a new intermediate low but the {lag.name} did not. "
                 "An unconfirmed low suggests the decline is losing force.")
    elif a.new_high and b.new_high and a.primary == b.primary == "up":
        status = "confirmed bull"
        L.append("Both averages made new intermediate highs in primary uptrends: the bull market is confirmed.")
    elif a.new_low and b.new_low and a.primary == b.primary == "down":
        status = "confirmed bear"
        L.append("Both averages made new intermediate lows in primary downtrends: the bear market is confirmed.")
    elif a.primary != b.primary:
        status = "non-confirmation (primary trends disagree)"
        L.append(f"The primary trends disagree (Industrials {a.primary}, Transports {b.primary}).")
    else:
        status = "mixed"
        L.append("The averages agree on direction but neither shows a fresh intermediate extreme to confirm.")
    return DowCheck(a, b, status, L)


@dataclass
class MonetaryBackdrop:
    fed_funds: float
    fed_funds_6m_change: float
    fed_funds_12m_change: float
    m2_yoy: float
    m2_3m_annualized: float
    lines: list[str] = field(default_factory=list)


def monetary_backdrop(fred: pd.DataFrame) -> MonetaryBackdrop:
    """``fred`` has monthly FEDFUNDS and M2SL columns (as fetched from FRED)."""
    ff = fred["FEDFUNDS"].dropna()
    m2 = fred["M2SL"].dropna()
    ff6 = float(ff.iloc[-1] - ff.iloc[-7]) if len(ff) > 6 else float("nan")
    ff12 = float(ff.iloc[-1] - ff.iloc[-13]) if len(ff) > 12 else float("nan")
    yoy = float(m2.iloc[-1] / m2.iloc[-13] - 1) if len(m2) > 12 else float("nan")
    ann3 = float((m2.iloc[-1] / m2.iloc[-4]) ** 4 - 1) if len(m2) > 3 else float("nan")
    policy = "easing" if ff6 < -0.1 else ("tightening" if ff6 > 0.1 else "on hold")
    money = "expanding" if ann3 > 0.03 else ("contracting" if ann3 < 0 else "growing slowly")
    lines = [
        f"Fed funds {ff.iloc[-1]:.2f}% ({ff.index[-1]:%b %Y}); {ff6:+.2f} pts over 6 months, {ff12:+.2f} over 12 -> policy {policy}.",
        f"M2 {yoy:+.1%} year over year, {ann3:+.1%} annualized over 3 months ({m2.index[-1]:%b %Y}) -> money supply {money}.",
    ]
    if policy == "tightening" and money != "expanding":
        lines.append("Backdrop: restrictive. Sperandeo treats tightening money as a headwind for primary uptrends.")
    elif policy == "easing" and money == "expanding":
        lines.append("Backdrop: accommodative, which tends to support primary uptrends.")
    else:
        lines.append("Backdrop: mixed.")
    return MonetaryBackdrop(float(ff.iloc[-1]), ff6, ff12, yoy, ann3, lines)
