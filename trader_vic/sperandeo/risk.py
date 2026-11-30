"""Rule 10 - Risk / reward and position sizing.

* Stop: just beyond the swing point whose violation would invalidate the
  setup (plus a small ATR buffer).
* Target: the next swing level in the trade's direction, or, failing that,
  the typical swing size from the trend-age statistics.
* R:R = reward / risk; anything under 3:1 is flagged (Sperandeo's minimum).
* Size: risk at most ``risk_pct`` of the account between entry and stop.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

MIN_RR = 3.0


def atr(df: pd.DataFrame, period: int = 14) -> float:
    h, lo, c = (df[k].to_numpy(dtype=float) for k in ("High", "Low", "Close"))
    if len(c) < 2:
        return float(h[-1] - lo[-1]) if len(c) else 0.0
    pc = np.concatenate([[c[0]], c[:-1]])
    tr = np.maximum.reduce([h - lo, np.abs(h - pc), np.abs(lo - pc)])
    return float(pd.Series(tr).rolling(period, min_periods=1).mean().iloc[-1])


@dataclass
class Target:
    price: float
    reason: str


@dataclass
class TradePlan:
    side: str                  # "long" or "short"
    setup: str
    entry: float
    stop: float
    stop_reason: str
    target: Target | None
    alt_targets: list[Target]
    account: float
    risk_pct: float
    shares: int = 0
    warnings: list[str] = field(default_factory=list)

    @property
    def risk_per_share(self) -> float:
        return abs(self.entry - self.stop)

    @property
    def reward_per_share(self) -> float | None:
        return None if self.target is None else abs(self.target.price - self.entry)

    @property
    def rr(self) -> float | None:
        if self.target is None or self.risk_per_share == 0:
            return None
        return self.reward_per_share / self.risk_per_share

    @property
    def rr_ok(self) -> bool:
        return self.rr is not None and self.rr >= MIN_RR

    @property
    def dollar_risk(self) -> float:
        return self.shares * self.risk_per_share

    @property
    def position_value(self) -> float:
        return self.shares * self.entry

    def explain(self) -> list[str]:
        L = [f"{self.side.upper()} setup ({self.setup}): entry {self.entry:.2f}, "
             f"stop {self.stop:.2f} ({self.stop_reason}), risk {self.risk_per_share:.2f}/share."]
        if self.target:
            L.append(f"Target {self.target.price:.2f} ({self.target.reason}) -> reward {self.reward_per_share:.2f}/share, "
                     f"R:R {self.rr:.2f}:1" + ("" if self.rr_ok else f"  ** BELOW {MIN_RR:.0f}:1 - Sperandeo would pass **"))
        else:
            L.append("No target could be set (no swing level or history in that direction).")
        for t in self.alt_targets:
            rr = abs(t.price - self.entry) / self.risk_per_share if self.risk_per_share else float("nan")
            L.append(f"  alt target {t.price:.2f} ({t.reason}) -> R:R {rr:.2f}:1")
        L.append(f"Size: {self.shares:,} shares (${self.position_value:,.0f}) risks ${self.dollar_risk:,.0f} = "
                 f"{self.dollar_risk / self.account:.2%} of a ${self.account:,.0f} account (limit {self.risk_pct:.2%}).")
        L += [f"  ! {w}" for w in self.warnings]
        return L


def position_size(account: float, risk_pct: float, entry: float, stop: float,
                  allow_fractional: bool = False) -> float:
    """Shares such that (entry - stop) * shares <= account * risk_pct,
    capped so the position never exceeds the account (no leverage)."""
    rps = abs(entry - stop)
    if rps <= 0 or entry <= 0:
        return 0
    raw = min(account * risk_pct / rps, account / entry)
    return raw if allow_fractional else math.floor(raw)


def plan_trade(
    side: str,
    setup: str,
    entry: float,
    invalidation: float,
    invalidation_reason: str,
    targets: list[Target],
    account: float = 100_000.0,
    risk_pct: float = 0.01,
    buffer: float = 0.0,
) -> TradePlan:
    if side not in ("long", "short"):
        raise ValueError("side must be 'long' or 'short'")
    long = side == "long"
    stop = invalidation - buffer if long else invalidation + buffer
    warnings: list[str] = []
    if (long and stop >= entry) or (not long and stop <= entry):
        warnings.append("price is already beyond the invalidation level: the setup is void")
    # targets arrive in priority order (next swing level first, then the
    # statistical move); keep only those on the profitable side of entry
    usable = [t for t in targets if (t.price > entry if long else t.price < entry)]
    target = usable[0] if usable else None
    reason = invalidation_reason + (f", with a {buffer:.2f} buffer beyond it" if buffer else "")
    plan = TradePlan(side, setup, entry, stop, reason, target, usable[1:], account, risk_pct, warnings=warnings)
    if not warnings:
        plan.shares = int(position_size(account, risk_pct, entry, stop))
    if plan.rr is not None and not plan.rr_ok:
        plan.warnings.append(f"R:R {plan.rr:.2f}:1 is under {MIN_RR:.0f}:1")
    return plan
