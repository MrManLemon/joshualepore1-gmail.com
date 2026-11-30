"""Alpha Vantage EARNINGS endpoint: ~20 years of quarterly EPS with report date and time.

Free tier = 25 requests/day, so results are cached for a week (config ttl_hours.alphavantage).
"""
from __future__ import annotations

import logging

import pandas as pd
import requests

from core.cache import DiskCache
from core.clients import to_vendor_symbol, with_retries

log = logging.getLogger(__name__)

URL = "https://www.alphavantage.co/query"
_TIMING = {"pre-market": "BMO", "post-market": "AMC"}


def normalize_av_earnings(payload: dict) -> pd.DataFrame | None:
    rows = payload.get("quarterlyEarnings") or []
    recs = []
    for r in rows:
        rd = pd.to_datetime(r.get("reportedDate"), errors="coerce")
        if pd.isna(rd):
            continue
        recs.append(
            {
                "report_date": rd.normalize(),
                "timing": _TIMING.get(str(r.get("reportTime", "")).lower(), "UNKNOWN"),
                "eps_est": pd.to_numeric(r.get("estimatedEPS"), errors="coerce"),
                "eps_act": pd.to_numeric(r.get("reportedEPS"), errors="coerce"),
                "fiscal_end": pd.to_datetime(r.get("fiscalDateEnding"), errors="coerce"),
            }
        )
    if not recs:
        return None
    return pd.DataFrame(recs).sort_values("report_date").reset_index(drop=True)


class AlphaVantageClient:
    def __init__(self, api_key: str | None, cache: DiskCache, ttl_hours: float):
        self.api_key = api_key
        self.cache = cache
        self.ttl = ttl_hours
        self._exhausted = False  # set when we hit the daily limit; stop calling for this run

    @property
    def enabled(self) -> bool:
        return bool(self.api_key) and not self._exhausted

    def earnings(self, symbol: str) -> pd.DataFrame | None:
        if not self.api_key:
            return None

        def fetch():
            if self._exhausted:
                return None
            resp = requests.get(
                URL,
                params={"function": "EARNINGS", "symbol": to_vendor_symbol(symbol), "apikey": self.api_key},
                timeout=20,
            )
            resp.raise_for_status()
            data = resp.json()
            if any(k in data for k in ("Note", "Information")):
                log.warning("Alpha Vantage limit reached; continuing with yfinance earnings only.")
                self._exhausted = True
                return None
            if "Error Message" in data:
                log.info("Alpha Vantage has no earnings for %s", symbol)
                return None
            return normalize_av_earnings(data)

        return self.cache.get_or_fetch(
            "av_earnings", symbol, lambda: with_retries(fetch, attempts=2, label=f"AV earnings {symbol}"), self.ttl
        )
