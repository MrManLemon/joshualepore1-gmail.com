"""Plain-text and JSON rendering of an :class:`Analysis`."""
from __future__ import annotations

import json
import textwrap
from dataclasses import dataclass, field

from .analyzer import Analysis, RuleResult
from .market import DowCheck, MonetaryBackdrop


@dataclass
class MarketContext:
    spy: Analysis | None = None
    dow: DowCheck | None = None
    money: MonetaryBackdrop | None = None
    errors: list[str] = field(default_factory=list)

    def rule(self) -> RuleResult:
        lines: list[str] = []
        fired = False
        status = []
        if self.spy is not None:
            lines.append(f"SPY: {self.spy.headline}")
            r = self.spy.r123
            if r is not None and r.count:
                lines.append(f"  SPY {r.headline()}")
            status.append(f"SPY primary {self.spy.trends['primary'].direction}")
        if self.dow is not None:
            lines += self.dow.lines
            fired |= self.dow.non_confirmation
            status.append(f"Dow {self.dow.status}")
        if self.money is not None:
            lines += self.money.lines
        lines += [f"(skipped: {e})" for e in self.errors]
        return RuleResult(9, "Market context", fired, "; ".join(status) or "not available", lines)


def _wrap(s: str, indent: str) -> str:
    return textwrap.fill(s, width=110, initial_indent=indent, subsequent_indent=indent + "  ")


def render_text(a: Analysis, market: MarketContext | None = None) -> str:
    rules = list(a.rules)
    if market is not None:
        rules.insert(8, market.rule())
    rules.sort(key=lambda r: r.number)
    out = [
        "=" * 110,
        f"{a.ticker}  |  close {a.close:.2f} on {a.asof:%Y-%m-%d}  |  {len(a.df)} bars",
        "=" * 110,
        _wrap("WHERE IT IS: " + a.headline, ""),
        "",
        "Rules that fired:",
    ]
    fired = [r for r in rules if r.fired]
    out += [f"  * ({r.number}) {r.name}: {r.status}" for r in fired] or ["  (none)"]
    out.append("")
    for r in rules:
        out.append(f"[{'FIRED' if r.fired else '  -  '}] ({r.number}) {r.name} - {r.status}")
        for d in r.details:
            out.append(_wrap(d, "      "))
    out.append("")
    out.append("Reminder: moving averages only confirm, trend age is odds not certainty, and nothing here is advice.")
    return "\n".join(out)


def to_dict(a: Analysis, market: MarketContext | None = None) -> dict:
    rules = list(a.rules) + ([market.rule()] if market else [])
    d = {
        "ticker": a.ticker,
        "asof": a.asof.strftime("%Y-%m-%d"),
        "close": a.close,
        "headline": a.headline,
        "trends": {k: {"direction": t.direction, "weakening": t.weakening,
                       "since": t.start.date.strftime("%Y-%m-%d") if t.start else None} for k, t in a.trends.items()},
        "reversal_123": None if a.r123 is None else {
            "trend": a.r123.trend, "signal": a.r123.signal, "count": a.r123.count,
            "conditions": [{"n": c.number, "name": c.name, "met": c.met,
                            "date": c.date.strftime("%Y-%m-%d") if c.date is not None else None, "detail": c.detail}
                           for c in a.r123.conditions]},
        "trend_age": {k: None if v is None else {"direction": v.direction, "bars": v.bars, "pct": v.pct,
                                                 "age_pctile": v.age_pctile, "size_pctile": v.size_pctile,
                                                 "p_longer": v.p_longer, "stage": v.stage()} for k, v in a.ages.items()},
        "plan": None if a.plan is None else {
            "side": a.plan.side, "setup": a.plan.setup, "entry": a.plan.entry, "stop": a.plan.stop,
            "target": a.plan.target.price if a.plan.target else None, "rr": a.plan.rr, "rr_ok": a.plan.rr_ok,
            "shares": a.plan.shares, "dollar_risk": a.plan.dollar_risk},
        "rules": [{"n": r.number, "name": r.name, "fired": r.fired, "status": r.status, "details": r.details}
                  for r in sorted(rules, key=lambda r: r.number)],
    }
    return d


def render_json(a: Analysis, market: MarketContext | None = None) -> str:
    return json.dumps(to_dict(a, market), indent=2, default=str)
