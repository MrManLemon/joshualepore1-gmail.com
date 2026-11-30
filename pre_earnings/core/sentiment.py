"""Headline sentiment in [-1, 1].

Default: VADER plus a small finance lexicon (VADER alone misreads "beats", "cuts guidance",
"downgrade", ...). Optional: FinBERT (ProsusAI/finbert) via transformers, which is better
on financial text but needs torch (~1 GB) and is slow on CPU the first time.
"""
from __future__ import annotations

import logging

log = logging.getLogger(__name__)

# Values on VADER's -4..+4 scale, loosely based on the Loughran-McDonald word lists.
FINANCE_LEXICON = {
    "beat": 2.0, "beats": 2.0, "tops": 1.8, "topped": 1.8, "exceeds": 1.8, "exceeded": 1.8,
    "surpasses": 1.8, "outperform": 1.8, "outperforms": 1.8, "upgrade": 2.2, "upgraded": 2.2,
    "upgrades": 2.0, "raises": 1.5, "raised": 1.2, "record": 1.2, "surge": 2.0, "surges": 2.0,
    "soar": 2.2, "soars": 2.2, "jumps": 1.6, "rally": 1.6, "rallies": 1.6, "bullish": 2.0,
    "buyback": 1.2, "dividend": 0.6, "accelerates": 1.2, "expands": 0.8, "wins": 1.5,
    "miss": -2.0, "misses": -2.0, "missed": -2.0, "downgrade": -2.2, "downgraded": -2.2,
    "downgrades": -2.0, "cuts": -1.5, "cut": -1.3, "lowers": -1.5, "lowered": -1.5,
    "slashes": -2.2, "plunge": -2.4, "plunges": -2.4, "tumbles": -2.0, "sinks": -1.8,
    "slumps": -1.8, "falls": -1.2, "drops": -1.2, "bearish": -2.0, "underperform": -1.8,
    "lawsuit": -1.8, "probe": -1.6, "investigation": -1.6, "recall": -1.8, "layoffs": -1.5,
    "warns": -2.0, "warning": -1.8, "bankruptcy": -3.0, "fraud": -3.0, "delays": -1.2,
    "weak": -1.6, "weaker": -1.6, "headwinds": -1.4, "shortfall": -1.8, "downbeat": -1.8,
    "subpoena": -1.8, "halts": -1.5, "suspends": -1.5, "decline": -1.2, "declines": -1.2,
}


class SentimentScorer:
    def __init__(self, model: str = "vader"):
        self.model = (model or "vader").lower()
        self._vader = None
        self._finbert = None
        if self.model == "finbert":
            try:
                from transformers import pipeline  # type: ignore

                self._finbert = pipeline("text-classification", model="ProsusAI/finbert", truncation=True)
            except Exception as exc:  # noqa: BLE001
                log.warning("FinBERT unavailable (%s); falling back to VADER.", exc)
                self.model = "vader"
        if self.model == "vader":
            from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer

            self._vader = SentimentIntensityAnalyzer()
            self._vader.lexicon.update(FINANCE_LEXICON)

    @property
    def name(self) -> str:
        return self.model

    def score(self, texts: list[str]) -> list[float]:
        if not texts:
            return []
        if self._finbert is not None:
            out = []
            for res in self._finbert(texts, batch_size=16):
                lab = res["label"].lower()
                out.append(res["score"] if lab == "positive" else -res["score"] if lab == "negative" else 0.0)
            return out
        return [self._vader.polarity_scores(t)["compound"] for t in texts]


_SCORERS: dict[str, SentimentScorer] = {}


def get_scorer(model: str = "vader") -> SentimentScorer:
    if model not in _SCORERS:
        _SCORERS[model] = SentimentScorer(model)
    return _SCORERS[model]
