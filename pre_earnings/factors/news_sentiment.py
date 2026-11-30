"""Factor 4 - Company news sentiment over the last 14 days, recency-weighted.

get_data() fetches headlines and attaches a sentiment value in [-1, 1] to each, so that
score() is a pure function of the data (easy to test, no model needed).
"""
from __future__ import annotations

import math

import pandas as pd

from core.normalize import centered
from core.sentiment import get_scorer
from factors.base import PIT, Factor


class NewsSentimentFactor(Factor):
    key = "news_sentiment"
    name = "News sentiment"
    point_in_time = PIT.FULL
    pit_note = "Alpaca/Benzinga headlines carry publish timestamps; only those before the 16:00 ET cutoff are used."

    def get_data(self, ticker, as_of_date=None):
        end = self.ctx.as_of_cutoff_utc(as_of_date)
        days = int(self.cfg.get("lookback_days", 14))
        start = end - pd.Timedelta(days=days)
        items = self.ctx.news(ticker, start, end)
        if items is None:
            return None  # no source configured or every source failed
        seen, uniq = set(), []
        for it in sorted(items, key=lambda x: x["created_at"], reverse=True):
            key = it["headline"].strip().lower()
            if key and key not in seen:
                seen.add(key)
                uniq.append(it)
        scorer = get_scorer(self.cfg.get("model", "vader"))
        texts = [
            (it["headline"] + ". " + it.get("summary", "")) if self.cfg.get("include_summary") else it["headline"]
            for it in uniq
        ]
        sents = scorer.score(texts)
        headlines = [
            {
                "headline": it["headline"],
                "age_days": max(0.0, (end - it["created_at"]).total_seconds() / 86400.0),
                "sentiment": float(s),
            }
            for it, s in zip(uniq, sents)
        ]
        return {"headlines": headlines, "lookback_days": days, "model": scorer.name}

    def score(self, data):
        if data is None:
            return None, "News unavailable (no Alpaca/Finnhub key, or API error)"
        hl = data.get("headlines") or []
        days = data.get("lookback_days", self.cfg.get("lookback_days", 14))
        if not hl:
            return 50.0, f"No headlines in last {days} days - neutral"
        half_life = float(self.cfg.get("half_life_days", 3))
        weights = [0.5 ** (h["age_days"] / half_life) for h in hl]
        wsum = sum(weights)
        wmean = sum(w * h["sentiment"] for w, h in zip(weights, hl)) / wsum
        raw = centered(wmean, float(self.cfg.get("sentiment_scale", 0.35)))
        # Shrink toward neutral when there are only a few headlines.
        k = float(self.cfg.get("shrinkage_n", 3))
        n = len(hl)
        sc = 50 + (raw - 50) * (n / (n + k))
        pos = sum(1 for h in hl if h["sentiment"] > 0.05)
        neg = sum(1 for h in hl if h["sentiment"] < -0.05)
        tone = "positive" if wmean > 0.05 else "negative" if wmean < -0.05 else "mixed/neutral"
        expl = f"{n} headlines/{days}d: {pos} pos, {neg} neg; recency-weighted tone {tone} ({wmean:+.2f})"
        if not math.isfinite(sc):
            return None, "Sentiment calculation failed"
        return sc, expl
