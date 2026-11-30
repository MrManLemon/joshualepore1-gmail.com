"""Factor 3 - Market trend: SPY and the sector ETF vs their 50/200-day SMA, plus VIX level."""
from __future__ import annotations

from core.indicators import sma
from core.normalize import centered, weighted_mean
from factors.base import PIT, Factor


def _trend_state(px):
    if px is None or len(px) < 50:
        return None
    close = px["Adj Close"]
    price = float(close.iloc[-1])
    s50 = float(sma(close, 50).iloc[-1])
    s200 = float(sma(close, 200).iloc[-1]) if len(close) >= 200 else None
    return {
        "dist50": (price / s50 - 1) * 100,
        "dist200": (price / s200 - 1) * 100 if s200 else None,
    }


class MarketTrendFactor(Factor):
    key = "market_trend"
    name = "Market trend"
    point_in_time = PIT.FULL
    pit_note = "Sector is today's classification; ETFs launched later (XLC 2018, XLRE 2015) are skipped before launch."

    def get_data(self, ticker, as_of_date=None):
        etf = self.ctx.sector_etf(ticker)
        bench = self.ctx.cfg["backtest"]["benchmark"]
        spy = _trend_state(self.ctx.prices(bench, as_of_date))
        sector = _trend_state(self.ctx.prices(etf, as_of_date)) if etf else None
        vix_px = self.ctx.prices("^VIX", as_of_date)
        vix = float(vix_px["Close"].iloc[-1]) if vix_px is not None and len(vix_px) else None
        if spy is None and sector is None and vix is None:
            return None
        return {"spy": spy, "sector": sector, "sector_etf": etf, "vix": vix, "benchmark": bench}

    def score(self, data):
        if not data:
            return None, "No market data"

        def idx_score(st):
            if not st:
                return None
            return weighted_mean(
                [(centered(st["dist50"], 4.0), 0.5), (centered(st["dist200"], 8.0) if st["dist200"] is not None else None, 0.5)]
            )

        def label(st, name):
            if not st:
                return None
            a50 = "above" if st["dist50"] > 0 else "below"
            if st["dist200"] is None:
                return f"{name} {a50} 50d"
            a200 = "above" if st["dist200"] > 0 else "below"
            return f"{name} {a50} 50d/{a200} 200d" if a50 != a200 else f"{name} {a50} 50d & 200d"

        vix = data.get("vix")
        s_vix = centered(-(vix - float(self.cfg.get("vix_neutral", 18))), float(self.cfg.get("vix_scale", 6))) if vix else None
        sc = weighted_mean([(idx_score(data.get("spy")), 0.35), (idx_score(data.get("sector")), 0.35), (s_vix, 0.30)])
        if sc is None:
            return None, "No usable market data"
        parts = [
            label(data.get("spy"), data.get("benchmark", "SPY")),
            label(data.get("sector"), data.get("sector_etf") or "sector"),
            f"VIX {vix:.1f}" if vix else None,
        ]
        if not data.get("sector_etf"):
            parts.append("(sector ETF unknown)")
        return sc, "; ".join(p for p in parts if p)
