"""Shared fixtures: synthetic market data and fake API clients (no network)."""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.config import load_config  # noqa: E402
from core.context import DataContext  # noqa: E402

TODAY = pd.Timestamp("2024-06-28")


def make_prices(n=1500, end=TODAY, drift=0.0004, vol=0.012, seed=1, start_price=100.0) -> pd.DataFrame:
    idx = pd.bdate_range(end=end, periods=n)
    rng = np.random.default_rng(seed)
    rets = rng.normal(drift, vol, n)
    close = start_price * np.exp(np.cumsum(rets))
    return pd.DataFrame(
        {
            "Open": close,
            "High": close * 1.01,
            "Low": close * 0.99,
            "Close": close,
            "Adj Close": close,
            "Volume": 1_000_000,
        },
        index=idx,
    )


def trend_prices(n=400, daily=0.002, end=TODAY) -> pd.DataFrame:
    """Deterministic steady trend (daily > 0 up, < 0 down)."""
    idx = pd.bdate_range(end=end, periods=n)
    close = 100 * np.exp(daily * np.arange(n))
    return pd.DataFrame(
        {"Open": close, "High": close * 1.005, "Low": close * 0.995, "Close": close, "Adj Close": close, "Volume": 1},
        index=idx,
    )


def make_earnings(prices: pd.DataFrame, every=63, est=1.0, beat=0.08, hour=16, minute=30, growth=0.02) -> pd.DataFrame:
    """Quarterly reports at a given time of day (default after the close)."""
    idx = prices.index
    rows = []
    e = est
    for i in range(40, len(idx) - 2, every):
        ts = idx[i] + pd.Timedelta(hours=hour, minutes=minute)
        rows.append({"ts": ts, "eps_est": round(e, 3), "eps_act": round(e * (1 + beat), 3)})
        e *= 1 + growth
    return pd.DataFrame(rows)


class FakeYF:
    def __init__(self, prices=None, info=None, earnings=None, calendar=None, estimates=None, industry=None, options=None):
        self._prices = prices or {}
        self._info = info or {}
        self._earn = earnings or {}
        self._cal = calendar or {}
        self._est = estimates or {}
        self._ind = industry or {}
        self._options = options or {}

    def history(self, s):
        return self._prices.get(s)

    def info(self, s):
        return self._info.get(s, {})

    def earnings_dates(self, s):
        return self._earn.get(s)

    def calendar(self, s):
        return self._cal.get(s, {})

    def estimates(self, s):
        return self._est.get(s)

    def industry_peers(self, s):
        return self._ind.get(s)

    def option_expiries(self, s):
        return list(self._options.get(s, {}).keys()) or None

    def option_chain(self, s, e):
        return self._options.get(s, {}).get(e)


class Disabled:
    enabled = False

    def __getattr__(self, name):
        return lambda *a, **k: None


class FakeNews:
    """Returns ALL items regardless of window, so the context's own filtering is exercised."""

    enabled = True

    def __init__(self, items):
        self.items = items

    def news(self, symbol, start, end, ttl):
        return list(self.items.get(symbol, [])) if self.items is not None else None


def make_ctx(yf: FakeYF, news=None, today=TODAY, cfg=None) -> DataContext:
    clients = SimpleNamespace(
        yf=yf,
        av=Disabled(),
        finnhub=Disabled(),
        alpaca=FakeNews(news) if news is not None else Disabled(),
    )
    return DataContext(cfg or load_config(), clients=clients, today=today)


@pytest.fixture
def cfg():
    return load_config()
