"""Factor 5 - Valuation: P/E vs own 5-year history and sector peers, plus 52-week range position.

P/E vs own history is computed consistently as price / trailing-4-quarter reported EPS (the
adjusted EPS Yahoo/Alpha Vantage report), both now and at each past report. This is
point-in-time. Forward P/E and peer P/Es come from today's Yahoo quote and are used only
when scoring live (excluded from the backtest).

Cheaper than the reference -> higher score. Near the 52-week low -> mildly higher score
(the trend factor already rewards momentum, so this one leans value).
"""
from __future__ import annotations

import statistics

import pandas as pd

from core.normalize import centered, is_num, weighted_mean
from factors.base import PIT, Factor


def _pos_pe(x) -> float | None:
    return float(x) if is_num(x) and float(x) > 0 else None


class ValuationFactor(Factor):
    key = "valuation"
    name = "Valuation"
    point_in_time = PIT.PARTIAL
    pit_note = "Backtest uses trailing P/E vs own history + 52-wk range only; forward P/E and peer P/E are current-only."

    def get_data(self, ticker, as_of_date=None):
        px = self.ctx.prices(ticker, as_of_date)
        if px is None or px.empty:
            return None
        as_of = self.ctx.resolve_as_of(as_of_date)
        close = px["Close"]
        price = float(close.iloc[-1])
        data: dict = {"price": price}

        # 52-week range (split-adjusted raw prices, same basis as Close)
        last = px.iloc[-252:]
        hi = float(last["High"].max() if "High" in last else last["Close"].max())
        lo = float(last["Low"].min() if "Low" in last else last["Close"].min())
        data["range_pos"] = (price - lo) / (hi - lo) if hi > lo else None

        # Trailing P/E now and history, from reported EPS
        ev = self.ctx.earnings_events(ticker, as_of_date)
        if ev is not None and len(ev) >= 4:
            eps = ev["eps_act"].astype(float).tolist()
            recent_ok = (as_of - ev["report_date"].iloc[-1]).days <= 150  # last report not stale
            ttm = sum(eps[-4:])
            data["ttm_eps"] = ttm if recent_ok else None
            data["pe_now"] = price / ttm if recent_ok and ttm > 0 else None
            years = float(self.cfg.get("history_years", 5))
            start = as_of - pd.Timedelta(days=int(365.25 * years))
            hist = []
            for i in range(3, len(ev)):
                d0 = ev["day0_date"].iloc[i]
                if pd.isna(d0) or d0 < start:
                    continue
                t = sum(eps[i - 3 : i + 1])
                if t <= 0 or d0 not in close.index:
                    continue
                hist.append(float(close.loc[d0]) / t)
            data["pe_hist"] = hist
        else:
            data["ttm_eps"] = None
            data["pe_now"] = None
            data["pe_hist"] = []

        # Live-only parts: Yahoo trailing/forward P/E and peers
        if self.ctx.is_live(as_of_date):
            info = self.ctx.info(ticker)
            data["yahoo_trailing_pe"] = _pos_pe(info.get("trailingPE"))
            data["forward_pe"] = _pos_pe(info.get("forwardPE"))
            if data.get("ttm_eps") is None and is_num(info.get("trailingEps")):
                data["ttm_eps"] = float(info["trailingEps"])
            peers, _src = self.ctx.peers(ticker)
            tp, fp = [], []
            for p in peers:
                pi = self.ctx.info(p)
                if _pos_pe(pi.get("trailingPE")):
                    tp.append(float(pi["trailingPE"]))
                if _pos_pe(pi.get("forwardPE")):
                    fp.append(float(pi["forwardPE"]))
            data["peer_trailing_pe"] = statistics.median(tp) if tp else None
            data["peer_forward_pe"] = statistics.median(fp) if fp else None
            data["peers"] = peers
        return data

    def score(self, data):
        if not data:
            return None, "No valuation data"
        c = self.cfg
        scale = float(c.get("pe_scale", 0.35))

        def rel(x, ref):  # >50 when x is cheaper than ref
            return centered(-(x / ref - 1.0), scale) if x and ref else None

        comps, parts = [], []
        ttm = data.get("ttm_eps")
        negative = ttm is not None and ttm <= 0
        hist = [h for h in (data.get("pe_hist") or []) if is_num(h)]
        hist_med = statistics.median(hist) if len(hist) >= 4 else None
        pe_now = data.get("pe_now")

        if negative:
            comps.append((float(c.get("negative_eps_score", 40)), 0.35))
            parts.append(f"negative trailing EPS ({ttm:.2f}) - P/E not meaningful")
        elif pe_now and hist_med:
            comps.append((rel(pe_now, hist_med), 0.35))
            parts.append(f"P/E {pe_now:.1f} vs 5y median {hist_med:.1f} ({(pe_now / hist_med - 1) * 100:+.0f}%)")
        elif pe_now:
            parts.append(f"P/E {pe_now:.1f} (too little history for 5y median)")

        fwd = data.get("forward_pe")
        if fwd and hist_med and not negative:
            comps.append((rel(fwd, hist_med), 0.15))
            parts.append(f"fwd P/E {fwd:.1f}")
        ytr, ptr = data.get("yahoo_trailing_pe"), data.get("peer_trailing_pe")
        if ytr and ptr:
            comps.append((rel(ytr, ptr), 0.15))
            parts.append(f"trailing vs peers {ytr:.1f}/{ptr:.1f}")
        pfw = data.get("peer_forward_pe")
        if fwd and pfw:
            comps.append((rel(fwd, pfw), 0.15))
            parts.append(f"fwd vs peers {fwd:.1f}/{pfw:.1f}")

        rp = data.get("range_pos")
        if rp is not None:
            strength = float(c.get("range_weight_strength", 30))
            comps.append((50 + strength * (0.5 - rp) * 2, 0.20))
            parts.append(f"{rp * 100:.0f}% of 52-wk range")

        sc = weighted_mean(comps)
        if sc is None:
            return None, "No usable P/E or price-range data"
        return sc, "; ".join(parts)
