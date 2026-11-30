"""Factor 6 - 14-day RSI.

contrarian (default): RSI <= oversold scores 70-100 (bullish), RSI >= overbought scores
0-30 (bearish), linear in between (RSI 50 -> 50 with default bands).
momentum: the same curve inverted (100 - score).
"""
from __future__ import annotations

from core.indicators import rsi_wilder
from core.normalize import clip
from factors.base import PIT, Factor


def rsi_to_score(rsi: float, oversold: float = 30, overbought: float = 70, mode: str = "contrarian") -> float:
    if not 0 < oversold < overbought < 100:
        raise ValueError("need 0 < oversold < overbought < 100")
    if rsi <= oversold:
        s = 70 + 30 * (oversold - rsi) / oversold
    elif rsi >= overbought:
        s = 30 - 30 * (rsi - overbought) / (100 - overbought)
    else:
        s = 70 - 40 * (rsi - oversold) / (overbought - oversold)
    s = clip(s)
    return 100 - s if mode == "momentum" else s


class RSIFactor(Factor):
    key = "rsi"
    name = "RSI"
    point_in_time = PIT.FULL

    def get_data(self, ticker, as_of_date=None):
        period = int(self.cfg.get("period", 14))
        px = self.ctx.prices(ticker, as_of_date)
        if px is None or len(px) < period * 3:
            return None
        r = rsi_wilder(px["Adj Close"], period).iloc[-1]
        return {"rsi": float(r), "period": period}

    def score(self, data):
        if not data or data.get("rsi") is None:
            return None, "Not enough price history for RSI"
        c = self.cfg
        lo, hi, mode = float(c.get("oversold", 30)), float(c.get("overbought", 70)), c.get("mode", "contrarian")
        r = data["rsi"]
        s = rsi_to_score(r, lo, hi, mode)
        zone = "oversold" if r <= lo else "overbought" if r >= hi else "neutral zone"
        return s, f"RSI({data.get('period', 14)}) = {r:.1f} ({zone}; {mode} scoring, bands {lo:.0f}/{hi:.0f})"
