"""yfinance wrapper with caching and normalized outputs.

yfinance scrapes Yahoo and breaks/rate-limits from time to time. Everything here returns
None (or an empty dict) on failure so callers can drop the affected factor.
"""
from __future__ import annotations

import logging
from typing import Any

import pandas as pd

from core.cache import DiskCache
from core.clients import with_retries

log = logging.getLogger(__name__)


def _find_col(df: pd.DataFrame, *needles: str) -> str | None:
    for c in df.columns:
        lc = str(c).lower()
        if all(n in lc for n in needles):
            return c
    return None


def _naive_ny(idx) -> pd.DatetimeIndex:
    idx = pd.DatetimeIndex(pd.to_datetime(idx))
    if idx.tz is not None:
        idx = idx.tz_convert("America/New_York").tz_localize(None)
    return idx


def normalize_earnings_dates(df: pd.DataFrame | None) -> pd.DataFrame | None:
    """yfinance get_earnings_dates() -> DataFrame[ts, eps_est, eps_act] sorted ascending.

    ts is a naive America/New_York timestamp; its time of day encodes BMO/AMC.
    """
    if df is None or len(df) == 0:
        return None
    df = df.copy()
    if "Event Type" in df.columns:
        df = df[df["Event Type"].astype(str).str.contains("Earn", case=False, na=False)]
    est_c = _find_col(df, "estimate")
    act_c = _find_col(df, "reported")
    out = pd.DataFrame(
        {
            "ts": _naive_ny(df.index),
            "eps_est": pd.to_numeric(df[est_c], errors="coerce").values if est_c else float("nan"),
            "eps_act": pd.to_numeric(df[act_c], errors="coerce").values if act_c else float("nan"),
        }
    )
    out = out.dropna(subset=["ts"]).drop_duplicates(subset=["ts"]).sort_values("ts")
    return out.reset_index(drop=True)


class YFClient:
    def __init__(self, cache: DiskCache, ttl: dict, earnings_limit: int = 60):
        self.cache = cache
        self.ttl = ttl
        self.earnings_limit = max(1, min(100, int(earnings_limit)))
        import yfinance as yf  # imported lazily so tests don't need network libs configured

        self._yf = yf

    # ---- prices -----------------------------------------------------------------
    def history(self, symbol: str) -> pd.DataFrame | None:
        """Full daily history, split-adjusted Close plus dividend-adjusted 'Adj Close'."""

        def fetch():
            df = self._yf.Ticker(symbol).history(period="max", auto_adjust=False, actions=False)
            if df is None or df.empty:
                raise RuntimeError(f"no price history for {symbol}")
            df.index = _naive_ny(df.index).normalize()
            if "Adj Close" not in df.columns:
                df["Adj Close"] = df["Close"]
            cols = [c for c in ["Open", "High", "Low", "Close", "Adj Close", "Volume"] if c in df.columns]
            return df[cols][~df.index.duplicated(keep="last")].sort_index()

        return self.cache.get_or_fetch(
            "yf_history", symbol, lambda: with_retries(fetch, label=f"yf history {symbol}"), self.ttl["prices"]
        )

    # ---- fundamentals / metadata -----------------------------------------------------
    def info(self, symbol: str) -> dict[str, Any]:
        def fetch():
            info = self._yf.Ticker(symbol).get_info()
            if not info:
                raise RuntimeError(f"empty info for {symbol}")
            return dict(info)

        res = self.cache.get_or_fetch(
            "yf_info", symbol, lambda: with_retries(fetch, label=f"yf info {symbol}"), self.ttl["info"]
        )
        return res or {}

    def earnings_dates(self, symbol: str) -> pd.DataFrame | None:
        def fetch():
            raw = self._yf.Ticker(symbol).get_earnings_dates(limit=self.earnings_limit)
            norm = normalize_earnings_dates(raw)
            if norm is None:
                raise RuntimeError(f"no earnings dates for {symbol}")
            return norm

        return self.cache.get_or_fetch(
            "yf_earnings_dates",
            f"{symbol}_{self.earnings_limit}",
            lambda: with_retries(fetch, attempts=2, label=f"yf earnings {symbol}"),
            self.ttl["earnings"],
        )

    def calendar(self, symbol: str) -> dict[str, Any]:
        def fetch():
            cal = self._yf.Ticker(symbol).calendar
            if isinstance(cal, pd.DataFrame):  # very old yfinance versions
                cal = cal.to_dict()
            return dict(cal or {})

        res = self.cache.get_or_fetch(
            "yf_calendar", symbol, lambda: with_retries(fetch, attempts=2, label=f"yf calendar {symbol}"),
            self.ttl["calendar"],
        )
        return res or {}

    def estimates(self, symbol: str) -> dict[str, Any] | None:
        """Analyst estimate tables as plain dicts: {table: {period: {field: value}}}."""

        def fetch():
            t = self._yf.Ticker(symbol)
            out: dict[str, Any] = {}
            for name in ("earnings_estimate", "revenue_estimate", "eps_trend", "eps_revisions"):
                try:
                    df = getattr(t, name)
                except Exception as exc:  # noqa: BLE001
                    log.debug("yf %s %s failed: %s", symbol, name, exc)
                    df = None
                if isinstance(df, pd.DataFrame) and not df.empty:
                    out[name] = {
                        str(period): {str(k).lower(): v for k, v in row.items()}
                        for period, row in df.to_dict(orient="index").items()
                    }
            if not out:
                raise RuntimeError(f"no estimates for {symbol}")
            return out

        return self.cache.get_or_fetch(
            "yf_estimates", symbol, lambda: with_retries(fetch, attempts=2, label=f"yf estimates {symbol}"),
            self.ttl["estimates"],
        )

    def option_expiries(self, symbol: str) -> list[str] | None:
        """Listed option expiry dates (YYYY-MM-DD), current snapshot."""

        def fetch():
            exps = list(self._yf.Ticker(symbol).options or [])
            if not exps:
                raise RuntimeError(f"no listed options for {symbol}")
            return exps

        return self.cache.get_or_fetch(
            "yf_option_expiries", symbol, lambda: with_retries(fetch, attempts=4, base_delay=5, label=f"yf options {symbol}"),
            self.ttl["options"],
        )

    def option_chain(self, symbol: str, expiry: str) -> dict | None:
        """{'calls': df, 'puts': df, 'spot': float|None} with columns
        strike, bid, ask, last, volume, oi, iv (current snapshot)."""

        def fetch():
            oc = self._yf.Ticker(symbol).option_chain(expiry)
            ren = {"lastPrice": "last", "openInterest": "oi", "impliedVolatility": "iv"}
            cols = ["strike", "bid", "ask", "last", "volume", "oi", "iv"]

            def trim(df):
                df = df.rename(columns=ren)
                for c in cols:
                    if c not in df.columns:
                        df[c] = float("nan")
                return df[cols].apply(pd.to_numeric, errors="coerce").reset_index(drop=True)

            und = getattr(oc, "underlying", None) or {}
            spot = und.get("regularMarketPrice") if isinstance(und, dict) else None
            return {"calls": trim(oc.calls), "puts": trim(oc.puts), "spot": spot}

        return self.cache.get_or_fetch(
            "yf_option_chain", f"{symbol}_{expiry}",
            lambda: with_retries(fetch, attempts=4, base_delay=5, label=f"yf chain {symbol} {expiry}"), self.ttl["options"],
        )

    def industry_peers(self, symbol: str) -> list[str] | None:
        """Top companies in the same Yahoo industry (current membership)."""

        def fetch():
            key = self.info(symbol).get("industryKey")
            if not key:
                raise RuntimeError(f"no industryKey for {symbol}")
            top = self._yf.Industry(key).top_companies
            if top is None or len(top) == 0:
                raise RuntimeError(f"no top companies for industry {key}")
            return [str(s).upper() for s in top.index]

        return self.cache.get_or_fetch(
            "yf_industry_peers", symbol, lambda: with_retries(fetch, attempts=2, label=f"yf peers {symbol}"),
            self.ttl["peers"],
        )
