"""Fees, edge and the YES / NO / NO TRADE recommendation."""
from __future__ import annotations

import math
from dataclasses import dataclass

from .config import EXCHANGE_FEE_FLAT, KALSHI_TAKER_RATE, ROBINHOOD_COMMISSION


def fee_per_contract(price: float, model: str = "flat") -> float:
    """$ fee per contract for buying at `price` ($0-1).
    flat   : Robinhood commission + flat exchange fee (default, UNVERIFIED)
    kalshi : Robinhood commission + Kalshi taker formula ceil(0.07 P (1-P)) to the cent
    none   : 0
    """
    if model == "none":
        return 0.0
    if model == "flat":
        return ROBINHOOD_COMMISSION + EXCHANGE_FEE_FLAT
    if model == "kalshi":
        ex = math.ceil(KALSHI_TAKER_RATE * price * (1 - price) * 100 - 1e-9) / 100
        return ROBINHOOD_COMMISSION + ex
    raise ValueError(model)


@dataclass
class Decision:
    p_yes: float
    yes_price: float
    no_price: float
    ev_yes: float      # $ per contract after fees, buying YES
    ev_no: float       # $ per contract after fees, buying NO
    action: str        # YES | NO | NO TRADE
    reason: str

    def summary(self) -> str:
        return (f"P(YES)={self.p_yes:.3f}  YES@{self.yes_price*100:.0f}c EV={self.ev_yes*100:+.1f}c  "
                f"NO@{self.no_price*100:.0f}c EV={self.ev_no*100:+.1f}c  ->  {self.action} ({self.reason})")


def decide(p_yes: float, yes_cents: float, no_cents: float | None = None, fee_model: str = "flat",
           min_edge_cents: float = 3.0, min_price_cents: float = 3.0, blocked_reason: str | None = None) -> Decision:
    """Pick the side with positive EV after fees exceeding `min_edge_cents`.
    NO price defaults to 100 - YES (ignores the bid/ask spread: pass the
    actual NO ask if you have it). Contracts priced below `min_price_cents`
    on the side bought are skipped: tail probabilities are where model
    error dominates."""
    yes = yes_cents / 100.0
    no = (100.0 - yes_cents if no_cents is None else no_cents) / 100.0
    ev_yes = p_yes - yes - fee_per_contract(yes, fee_model)
    ev_no = (1 - p_yes) - no - fee_per_contract(no, fee_model)
    thr = min_edge_cents / 100.0
    if blocked_reason:
        return Decision(p_yes, yes, no, ev_yes, ev_no, "NO TRADE", blocked_reason)
    best, ev, px = ("YES", ev_yes, yes) if ev_yes >= ev_no else ("NO", ev_no, no)
    if ev < thr:
        return Decision(p_yes, yes, no, ev_yes, ev_no, "NO TRADE",
                        f"best EV {ev*100:+.1f}c < {min_edge_cents:.1f}c threshold")
    if px * 100 < min_price_cents:
        return Decision(p_yes, yes, no, ev_yes, ev_no, "NO TRADE", f"{best} price below {min_price_cents:.0f}c floor")
    return Decision(p_yes, yes, no, ev_yes, ev_no, best, f"edge {ev*100:+.1f}c after fees")
