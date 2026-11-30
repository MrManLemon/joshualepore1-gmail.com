"""Factor 2 - Stock trend: price vs 20/50/200-day SMA, 50-day slope, 1M and 3M returns."""
from __future__ import annotations

from core.indicators import pct_return, slope_pct, sma
from core.normalize import centered, fmt_pct, weighted_mean
from factors.base import PIT, Factor


class StockTrendFactor(Factor):
    key = "stock_trend"
    name = "Stock trend"
    point_in_time = PIT.FULL

    def get_data(self, ticker, as_of_date=None):
        px = self.ctx.prices(ticker, as_of_date)
        if px is None or len(px) < 25:
            return None
        close = px["Adj Close"]
        price = float(close.iloc[-1])
        out = {"price": price, "smas": {}}
        for n in (20, 50, 200):
            s = sma(close, n)
            out["smas"][n] = float(s.iloc[-1]) if len(close) >= n else None
        lookback = int(self.cfg.get("slope_lookback", 20))
        out["slope50_pct"] = slope_pct(sma(close, 50), lookback) if len(close) >= 50 + lookback else None
        out["ret_1m"] = pct_return(close, 21)
        out["ret_3m"] = pct_return(close, 63)
        if len(close) < 200:
            out["_flags"] = ["<200 days of history: 200-day SMA skipped"]
        return out

    def score(self, data):
        if not data or data.get("price") is None:
            return None, "No price data"
        price = data["price"]
        dist = {n: (price / v - 1) * 100 for n, v in (data.get("smas") or {}).items() if v}
        if not dist:
            return None, "Not enough history for moving averages"
        # Distance above/below each SMA, wider tolerance for longer averages.
        scales = {20: 4.0, 50: 7.0, 200: 12.0}
        s_sma = weighted_mean([(centered(d, scales[n]), 1.0) for n, d in dist.items()])
        slope = data.get("slope50_pct")
        r1, r3 = data.get("ret_1m"), data.get("ret_3m")
        sc = weighted_mean(
            [
                (s_sma, 0.40),
                (centered(slope, 3.0) if slope is not None else None, 0.20),
                (centered(r1, 8.0) if r1 is not None else None, 0.20),
                (centered(r3, 15.0) if r3 is not None else None, 0.20),
            ]
        )
        above = [f"{n}d" for n, d in sorted(dist.items()) if d > 0]
        below = [f"{n}d" for n, d in sorted(dist.items()) if d <= 0]
        parts = []
        if above:
            parts.append("above " + "/".join(above))
        if below:
            parts.append("below " + "/".join(below))
        expl = (
            f"Price {' & '.join(parts)} SMA; 50d slope {fmt_pct(slope)}, "
            f"1M {fmt_pct(r1)}, 3M {fmt_pct(r3)}"
        )
        return sc, expl
