"""Factor 8 - Forward outlook: analyst estimates, estimate revisions and guidance direction.

Yahoo only exposes the CURRENT snapshot of estimates/revisions, so this factor cannot be
backtested: get_data() returns None whenever as_of_date is in the past.

Periods: '0q' = the quarter about to be reported, '0y' = current fiscal year.
Guidance is a crude headline keyword heuristic (no free structured source) and has a small weight.
"""
from __future__ import annotations

import re

import pandas as pd

from core.normalize import centered, fmt_pct, is_num, weighted_mean
from factors.base import PIT, Factor

_GUIDE = r"(guidance|outlook|forecast|full[- ]year view|fy view)"
RAISE_RE = re.compile(
    rf"\b(raises?|raised|lifts?|lifted|boosts?|boosted|ups|hikes?|hiked|increases?|increased)\b.{{0,40}}\b{_GUIDE}"
    rf"|\b{_GUIDE}\b.{{0,25}}\b(above|tops|beats|ahead of)\b",
    re.I,
)
CUT_RE = re.compile(
    rf"\b(cuts?|lowers?|lowered|reduces?|reduced|slashes|slashed|trims?|trimmed|withdraws?|withdrawn|pulls?)\b.{{0,40}}\b{_GUIDE}"
    rf"|\b{_GUIDE}\b.{{0,25}}\b(below|misses|short of|disappoints?)\b",
    re.I,
)


def classify_guidance(headline: str) -> int:
    """+1 raise, -1 cut, 0 none/ambiguous."""
    up, down = bool(RAISE_RE.search(headline)), bool(CUT_RE.search(headline))
    return 0 if up == down else (1 if up else -1)


def _get(d: dict, *names):
    for n in names:
        if n.lower() in d and is_num(d[n.lower()]):
            return float(d[n.lower()])
    return None


class ForwardOutlookFactor(Factor):
    key = "forward_outlook"
    name = "Forward outlook"
    point_in_time = PIT.NONE
    pit_note = "Analyst estimates/revisions are current-only on free sources; excluded from backtest."

    def get_data(self, ticker, as_of_date=None):
        if not self.ctx.is_live(as_of_date):
            return None
        est = self.ctx.estimates(ticker)
        if not est:
            return None
        data = {"periods": {}}
        for period in ("0q", "0y"):
            ee = est.get("earnings_estimate", {}).get(period, {})
            re_ = est.get("revenue_estimate", {}).get(period, {})
            tr = est.get("eps_trend", {}).get(period, {})
            rv = est.get("eps_revisions", {}).get(period, {})
            data["periods"][period] = {
                "eps_avg": _get(ee, "avg"),
                "eps_growth": _get(ee, "growth"),
                "analysts": _get(ee, "numberOfAnalysts"),
                "rev_growth": _get(re_, "growth"),
                "trend_current": _get(tr, "current"),
                "trend_30d": _get(tr, "30daysAgo"),
                "trend_90d": _get(tr, "90daysAgo"),
                "up_30d": _get(rv, "upLast30days"),
                "down_30d": _get(rv, "downLast30days", "downLast30Days"),
            }
        # Guidance heuristic from recent headlines
        end = self.ctx.as_of_cutoff_utc(as_of_date)
        start = end - pd.Timedelta(days=int(self.cfg.get("guidance_lookback_days", 45)))
        news = self.ctx.news(ticker, start, end)
        if news is not None:
            sig = [classify_guidance(n["headline"]) for n in news]
            data["guidance_raises"] = sum(1 for s in sig if s > 0)
            data["guidance_cuts"] = sum(1 for s in sig if s < 0)
        return data

    def score(self, data):
        if not data or not data.get("periods"):
            return None, "Analyst estimates unavailable (or historical date: current-only data)"
        comps, parts = [], []
        q = data["periods"].get("0q", {})
        y = data["periods"].get("0y", {})

        # 1) Expected growth
        g = []
        if q.get("eps_growth") is not None:
            g.append((centered(q["eps_growth"] - 0.05, 0.15), 0.15))
            parts.append(f"next-Q EPS growth {fmt_pct(q['eps_growth'] * 100, 0)}")
        if q.get("rev_growth") is not None:
            g.append((centered(q["rev_growth"] - 0.04, 0.10), 0.10))
            parts.append(f"rev {fmt_pct(q['rev_growth'] * 100, 0)}")
        if y.get("eps_growth") is not None:
            g.append((centered(y["eps_growth"] - 0.05, 0.15), 0.10))
        comps.extend(g)

        # 2) Revision breadth (analysts up vs down, last 30 days)
        rev_scores = []
        ups = downs = 0
        for p in (q, y):
            u, d = p.get("up_30d"), p.get("down_30d")
            if u is not None and d is not None and (u + d) > 0:
                rev_scores.append(50 + 40 * (u - d) / (u + d))
                ups += int(u)
                downs += int(d)
        if rev_scores:
            comps.append((sum(rev_scores) / len(rev_scores), 0.30))
            parts.append(f"30d revisions {ups} up/{downs} down")

        # 3) Consensus drift over 30 and 90 days
        drift_scores = []
        q90 = None
        for p in (q, y):
            cur = p.get("trend_current")
            for k in ("trend_30d", "trend_90d"):
                old = p.get(k)
                if cur is not None and old not in (None, 0):
                    d = (cur - old) / abs(old)
                    drift_scores.append(centered(d, 0.05))
                    if p is q and k == "trend_90d":
                        q90 = d
        if drift_scores:
            comps.append((sum(drift_scores) / len(drift_scores), 0.25))
            if q90 is not None:
                parts.append(f"next-Q EPS est {fmt_pct(q90 * 100)} vs 90d ago")

        # 4) Guidance (headline heuristic, low weight)
        r, c = data.get("guidance_raises", 0) or 0, data.get("guidance_cuts", 0) or 0
        if r + c > 0:
            comps.append((50 + 40 * (r - c) / (r + c), 0.10))
            parts.append(f"guidance headlines {r} raise/{c} cut")

        sc = weighted_mean(comps)
        if sc is None:
            return None, "Estimate tables present but empty"
        return sc, "; ".join(parts)
