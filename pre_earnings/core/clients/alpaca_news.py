"""Alpaca News API (Benzinga feed). Historical back to 2015, so it is usable point-in-time.

Calls the same REST endpoint alpaca-py's NewsClient wraps (GET /v1beta1/news). Using the
endpoint directly keeps this independent of alpaca-py version changes; your existing
ALPACA_API_KEY / ALPACA_SECRET_KEY (paper keys are fine) are used.
"""
from __future__ import annotations

import logging

import pandas as pd
import requests

from core.cache import DiskCache
from core.clients import to_vendor_symbol, with_retries

log = logging.getLogger(__name__)
URL = "https://data.alpaca.markets/v1beta1/news"


class AlpacaNewsClient:
    def __init__(self, key_id: str | None, secret: str | None, cache: DiskCache, max_items: int = 100):
        self.key_id = key_id
        self.secret = secret
        self.cache = cache
        self.max_items = max_items

    @property
    def enabled(self) -> bool:
        return bool(self.key_id and self.secret)

    def news(self, symbol: str, start: pd.Timestamp, end: pd.Timestamp, ttl_hours) -> list[dict] | None:
        """Headlines for `symbol` published in [start, end] (tz-aware UTC timestamps)."""
        if not self.enabled:
            return None

        def fetch():
            headers = {"APCA-API-KEY-ID": self.key_id, "APCA-API-SECRET-KEY": self.secret}
            params = {
                "symbols": to_vendor_symbol(symbol),
                "start": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "end": end.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "limit": 50,
                "sort": "desc",
                "include_content": "false",
            }
            out: list[dict] = []
            while len(out) < self.max_items:
                resp = requests.get(URL, headers=headers, params=params, timeout=20)
                if resp.status_code == 429:
                    raise RuntimeError("Alpaca rate limit (429)")
                resp.raise_for_status()
                data = resp.json()
                for it in data.get("news", []):
                    out.append(
                        {
                            "headline": it.get("headline") or "",
                            "summary": it.get("summary") or "",
                            "created_at": pd.Timestamp(it.get("created_at")).tz_convert("UTC"),
                            "source": f"alpaca:{it.get('source', '')}",
                        }
                    )
                token = data.get("next_page_token")
                if not token:
                    break
                params["page_token"] = token
            return out[: self.max_items]

        key = f"{symbol}_{start:%Y%m%d%H%M}_{end:%Y%m%d%H%M}"
        return self.cache.get_or_fetch(
            "alpaca_news", key, lambda: with_retries(fetch, label=f"alpaca news {symbol}"), ttl_hours
        )
