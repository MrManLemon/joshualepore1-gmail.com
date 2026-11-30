"""Finnhub free tier (60 calls/min): peers, company news (fallback), earnings calendar."""
from __future__ import annotations

import logging
from datetime import datetime, timezone

import pandas as pd
import requests

from core.cache import DiskCache
from core.clients import to_vendor_symbol, with_retries

log = logging.getLogger(__name__)
BASE = "https://finnhub.io/api/v1"


class FinnhubClient:
    def __init__(self, api_key: str | None, cache: DiskCache, ttl: dict):
        self.api_key = api_key
        self.cache = cache
        self.ttl = ttl

    @property
    def enabled(self) -> bool:
        return bool(self.api_key)

    def _get(self, path: str, **params):
        resp = requests.get(f"{BASE}{path}", params={**params, "token": self.api_key}, timeout=20)
        if resp.status_code == 429:
            raise RuntimeError("Finnhub rate limit (429)")
        resp.raise_for_status()
        return resp.json()

    def peers(self, symbol: str) -> list[str] | None:
        if not self.enabled:
            return None

        def fetch():
            data = self._get("/stock/peers", symbol=to_vendor_symbol(symbol))
            if not isinstance(data, list) or not data:
                return None
            return [str(s).upper().replace(".", "-") for s in data]

        return self.cache.get_or_fetch(
            "finnhub_peers", symbol, lambda: with_retries(fetch, label=f"finnhub peers {symbol}"), self.ttl["peers"]
        )

    def company_news(self, symbol: str, start: pd.Timestamp, end: pd.Timestamp, ttl_hours) -> list[dict] | None:
        if not self.enabled:
            return None

        def fetch():
            data = self._get(
                "/company-news",
                symbol=to_vendor_symbol(symbol),
                **{"from": start.strftime("%Y-%m-%d"), "to": end.strftime("%Y-%m-%d")},
            )
            if not isinstance(data, list):
                return None
            out = []
            for it in data:
                ts = it.get("datetime")
                if not ts:
                    continue
                out.append(
                    {
                        "headline": it.get("headline") or "",
                        "summary": it.get("summary") or "",
                        "created_at": pd.Timestamp(datetime.fromtimestamp(int(ts), tz=timezone.utc)),
                        "source": f"finnhub:{it.get('source', '')}",
                    }
                )
            return out

        key = f"{symbol}_{start:%Y%m%d}_{end:%Y%m%d}"
        return self.cache.get_or_fetch(
            "finnhub_news", key, lambda: with_retries(fetch, label=f"finnhub news {symbol}"), ttl_hours
        )

    def earnings_calendar(self, symbol: str, start: pd.Timestamp, end: pd.Timestamp) -> list[dict] | None:
        if not self.enabled:
            return None

        def fetch():
            data = self._get(
                "/calendar/earnings",
                symbol=to_vendor_symbol(symbol),
                **{"from": start.strftime("%Y-%m-%d"), "to": end.strftime("%Y-%m-%d")},
            )
            return list((data or {}).get("earningsCalendar") or [])

        key = f"{symbol}_{start:%Y%m%d}_{end:%Y%m%d}"
        return self.cache.get_or_fetch(
            "finnhub_calendar", key, lambda: with_retries(fetch, label=f"finnhub calendar {symbol}"),
            self.ttl["calendar"],
        )
