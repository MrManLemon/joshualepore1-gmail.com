"""DataContext: the single gateway factors use to read data.

Every accessor that takes `as_of` returns only information that was available at the
close of `as_of`. Factors never talk to API clients directly, which is what makes the
backtest point-in-time: the filtering lives here, in one place, and is unit-tested.
"""
from __future__ import annotations

import logging
from types import SimpleNamespace
from typing import Any

import pandas as pd

from core.cache import DiskCache, NullCache
from core.config import get_key, load_env, resolve_path
from core.events import attach_reactions, av_to_events, merge_events, yf_to_events

log = logging.getLogger(__name__)

NY = "America/New_York"


def build_clients(cfg: dict, cache: DiskCache) -> SimpleNamespace:
    from core.clients.alpaca_news import AlpacaNewsClient
    from core.clients.alphavantage_client import AlphaVantageClient
    from core.clients.finnhub_client import FinnhubClient
    from core.clients.yf_client import YFClient

    load_env()
    ttl = cfg["data"]["ttl_hours"]
    return SimpleNamespace(
        yf=YFClient(cache, ttl, cfg["data"]["earnings_dates_limit"]),
        av=AlphaVantageClient(get_key("ALPHAVANTAGE_API_KEY"), cache, ttl["alphavantage"]),
        finnhub=FinnhubClient(get_key("FINNHUB_API_KEY"), cache, ttl),
        alpaca=AlpacaNewsClient(
            get_key("ALPACA_API_KEY"), get_key("ALPACA_SECRET_KEY"), cache,
            cfg["factors"]["news_sentiment"]["max_headlines"],
        ),
    )


class DataContext:
    def __init__(self, cfg: dict, clients: Any = None, cache: DiskCache | None = None, today=None, use_cache=True):
        self.cfg = cfg
        self.today = pd.Timestamp(today if today is not None else pd.Timestamp.now(tz=NY).date()).normalize()
        if clients is None:
            if cache is None:
                cache = DiskCache(resolve_path(cfg, cfg["data"]["cache_dir"])) if use_cache else NullCache()
            clients = build_clients(cfg, cache)
        self.clients = clients
        self._prices: dict[str, pd.DataFrame | None] = {}
        self._events: dict[tuple[str, bool], pd.DataFrame] = {}

    # ---- time -----------------------------------------------------------------------
    def resolve_as_of(self, as_of) -> pd.Timestamp:
        return self.today if as_of is None else pd.Timestamp(as_of).normalize()

    def is_live(self, as_of) -> bool:
        """Live = scoring today. Current-only data (estimates, forward P/E...) is allowed only when live."""
        return self.resolve_as_of(as_of) >= self.today

    def as_of_cutoff_utc(self, as_of) -> pd.Timestamp:
        """Information cutoff: now when live, otherwise 16:00 New York on as_of."""
        if self.is_live(as_of):
            return pd.Timestamp.now(tz="UTC")
        d = self.resolve_as_of(as_of)
        return pd.Timestamp(d.year, d.month, d.day, 16, 0, tz=NY).tz_convert("UTC")

    # ---- prices -----------------------------------------------------------------------
    def _full_prices(self, symbol: str) -> pd.DataFrame | None:
        if symbol not in self._prices:
            self._prices[symbol] = self.clients.yf.history(symbol)
        return self._prices[symbol]

    def prices(self, symbol: str, as_of=None) -> pd.DataFrame | None:
        df = self._full_prices(symbol)
        if df is None or df.empty:
            return None
        out = df.loc[: self.resolve_as_of(as_of)]
        return out if not out.empty else None

    # ---- metadata -----------------------------------------------------------------------
    def info(self, symbol: str) -> dict:
        try:
            return self.clients.yf.info(symbol) or {}
        except Exception:  # noqa: BLE001
            return {}

    def sector_etf(self, symbol: str) -> str | None:
        sector = self.info(symbol).get("sector")
        return self.cfg["sector_etfs"].get(sector) if sector else None

    # ---- earnings -----------------------------------------------------------------------
    def _all_events(self, symbol: str, use_av: bool) -> pd.DataFrame:
        key = (symbol, use_av)
        if key not in self._events:
            yf_ev = yf_to_events(self.clients.yf.earnings_dates(symbol))
            av_ev = av_to_events(self.clients.av.earnings(symbol)) if use_av and self.clients.av.enabled else None
            merged = merge_events(av_ev, yf_ev) if av_ev is not None and not av_ev.empty else yf_ev
            bench = self._full_prices(self.cfg["backtest"]["benchmark"])
            self._events[key] = attach_reactions(merged, self._full_prices(symbol), bench)
        return self._events[key]

    def earnings_events(self, symbol: str, as_of=None, use_av: bool | None = None) -> pd.DataFrame:
        """Reported events whose reaction session closed on/before as_of (fully known then)."""
        if use_av is None:
            use_av = True
        ev = self._all_events(symbol, use_av)
        if ev.empty:
            return ev
        cutoff = self.resolve_as_of(as_of)
        known = ev[ev["eps_act"].notna() & ev["day0_date"].notna() & (ev["day0_date"] <= cutoff)]
        return known.reset_index(drop=True)

    def upcoming_earnings_rows(self, symbol: str) -> pd.DataFrame | None:
        """Raw yfinance rows for future reports (live only)."""
        df = self.clients.yf.earnings_dates(symbol)
        if df is None or df.empty:
            return None
        fut = df[(df["ts"].dt.normalize() >= self.today) & df["eps_act"].isna()]
        return fut if not fut.empty else None

    # ---- news -----------------------------------------------------------------------
    def news(self, symbol: str, start_utc: pd.Timestamp, end_utc: pd.Timestamp) -> list[dict] | None:
        """Headlines in [start, end]. None = every source failed or is unconfigured;
        [] = the sources answered and there was no news."""
        historical = end_utc < pd.Timestamp.now(tz="UTC") - pd.Timedelta(days=1)
        ttl = None if historical else self.cfg["data"]["ttl_hours"]["news_recent"]
        items = None
        if getattr(self.clients, "alpaca", None) is not None and self.clients.alpaca.enabled:
            items = self.clients.alpaca.news(symbol, start_utc, end_utc, ttl)
        if items is None and getattr(self.clients, "finnhub", None) is not None and self.clients.finnhub.enabled:
            items = self.clients.finnhub.company_news(symbol, start_utc, end_utc, ttl)
        if items is None:
            return None
        out = []
        for it in items:
            ts = pd.Timestamp(it["created_at"])
            ts = ts.tz_localize("UTC") if ts.tzinfo is None else ts.tz_convert("UTC")
            if start_utc <= ts <= end_utc:  # defensive: never trust the API's own filter
                out.append({**it, "created_at": ts})
        return out

    # ---- peers & estimates -----------------------------------------------------------------
    def peers(self, symbol: str) -> tuple[list[str], str]:
        """(peer list, source). Manual override > Finnhub > Yahoo industry leaders."""
        pcfg = self.cfg["factors"]["peer_earnings"]
        n = int(pcfg["max_peers"])
        override = pcfg["overrides"].get(symbol.upper())
        if override:
            return [p for p in override if p != symbol.upper()][:n], "config override"
        for source, fn in (("Finnhub", self.clients.finnhub.peers), ("Yahoo industry", self.clients.yf.industry_peers)):
            try:
                if source == "Finnhub" and not self.clients.finnhub.enabled:
                    continue
                lst = fn(symbol)
            except Exception:  # noqa: BLE001
                lst = None
            lst = [p for p in (lst or []) if p != symbol.upper() and "." not in p]
            if lst:
                return lst[:n], source
        return [], "none"

    def estimates(self, symbol: str) -> dict | None:
        return self.clients.yf.estimates(symbol)

    # ---- options (current snapshot only) ---------------------------------------------
    def option_expiries(self, symbol: str) -> list[str] | None:
        fn = getattr(self.clients.yf, "option_expiries", None)
        return fn(symbol) if fn else None

    def option_chain(self, symbol: str, expiry: str) -> dict | None:
        fn = getattr(self.clients.yf, "option_chain", None)
        return fn(symbol, expiry) if fn else None
