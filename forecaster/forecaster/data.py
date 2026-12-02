"""OHLCV loaders with a local parquet cache.

Canonical frame: UTC DatetimeIndex of bar *open* times, float columns
open/high/low/close/volume, sorted, unique. 1-minute bars are the base;
5m/15m are resampled from them (or fetched directly for long futures history).
"""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import requests

from .config import CACHE_DIR, AssetSpec

COLS = ["open", "high", "low", "close", "volume"]
UA = {"User-Agent": "short-horizon-forecaster/0.1"}
ET = "America/New_York"


# ---------------------------------------------------------------- cache ----
def _cache_path(source: str, symbol: str, interval: str):
    safe = symbol.replace("/", "_").replace("=", "_")
    return CACHE_DIR / f"{source}_{safe}_{interval}.parquet"


def load_cache(source: str, symbol: str, interval: str) -> pd.DataFrame:
    p = _cache_path(source, symbol, interval)
    if p.exists():
        return pd.read_parquet(p)
    return pd.DataFrame(columns=COLS, index=pd.DatetimeIndex([], tz="UTC"))


def save_cache(df: pd.DataFrame, source: str, symbol: str, interval: str) -> None:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    df.to_parquet(_cache_path(source, symbol, interval))


def _merge(old: pd.DataFrame, new: pd.DataFrame) -> pd.DataFrame:
    if old.empty:
        out = new
    elif new.empty:
        out = old
    else:
        out = pd.concat([old, new])
    out = out[~out.index.duplicated(keep="last")].sort_index()
    return out[COLS].astype(float)


# ------------------------------------------------------------- coinbase ----
def fetch_coinbase(product: str, start: datetime, end: datetime, granularity: int = 60) -> pd.DataFrame:
    """Coinbase Exchange public candles (max 300 per request)."""
    url = f"https://api.exchange.coinbase.com/products/{product}/candles"
    step = timedelta(seconds=granularity * 300)
    rows = []
    t = start
    while t < end:
        t2 = min(t + step, end)
        for attempt in range(5):
            r = requests.get(url, params={"granularity": granularity, "start": t.isoformat(), "end": t2.isoformat()},
                             headers=UA, timeout=20)
            if r.status_code == 429:
                time.sleep(1 + attempt)
                continue
            r.raise_for_status()
            rows.extend(r.json())
            break
        t = t2
        time.sleep(0.12)  # public limit is ~10 req/s
    if not rows:
        return pd.DataFrame(columns=COLS, index=pd.DatetimeIndex([], tz="UTC"))
    a = np.array(rows, dtype=float)  # time, low, high, open, close, volume
    df = pd.DataFrame({"open": a[:, 3], "high": a[:, 2], "low": a[:, 1], "close": a[:, 4], "volume": a[:, 5]},
                      index=pd.to_datetime(a[:, 0].astype("int64"), unit="s", utc=True))
    return _merge(pd.DataFrame(columns=COLS), df)


def coinbase_ticker(product: str) -> float:
    r = requests.get(f"https://api.exchange.coinbase.com/products/{product}/ticker", headers=UA, timeout=10)
    r.raise_for_status()
    return float(r.json()["price"])


# --------------------------------------------------------------- kraken ----
def fetch_kraken(pair: str, interval_min: int = 1) -> pd.DataFrame:
    """Kraken public OHLC. Only the most recent 720 bars are served."""
    r = requests.get("https://api.kraken.com/0/public/OHLC", params={"pair": pair, "interval": interval_min},
                     headers=UA, timeout=20)
    r.raise_for_status()
    j = r.json()
    if j.get("error"):
        raise RuntimeError(j["error"])
    key = next(k for k in j["result"] if k != "last")
    a = np.array(j["result"][key], dtype=float)  # time, o, h, l, c, vwap, vol, count
    df = pd.DataFrame({"open": a[:, 1], "high": a[:, 2], "low": a[:, 3], "close": a[:, 4], "volume": a[:, 6]},
                      index=pd.to_datetime(a[:, 0].astype("int64"), unit="s", utc=True))
    return df


# -------------------------------------------------------------- yfinance ---
def fetch_yahoo(ticker: str, interval: str = "1m", start: datetime | None = None,
                end: datetime | None = None) -> pd.DataFrame:
    """yfinance bars. Yahoo serves 1m bars for ~the last 30 days in <=7-day
    requests, and 5m/15m for ~60 days. CME futures quotes are delayed."""
    import yfinance as yf

    end = end or datetime.now(timezone.utc)
    max_back = {"1m": 29, "2m": 59, "5m": 59, "15m": 59}.get(interval, 59)
    start = max(start or end - timedelta(days=max_back), end - timedelta(days=max_back))
    chunk = timedelta(days=7 if interval == "1m" else 59)
    frames = []
    t = start
    while t < end:
        t2 = min(t + chunk, end)
        d = yf.download(ticker, start=t, end=t2, interval=interval, progress=False, auto_adjust=False,
                        prepost=True, threads=False)
        if d is not None and len(d):
            if isinstance(d.columns, pd.MultiIndex):
                d.columns = d.columns.get_level_values(0)
            d = d.rename(columns=str.lower)[COLS]
            d.index = d.index.tz_convert("UTC")
            frames.append(d)
        t = t2
    if not frames:
        return pd.DataFrame(columns=COLS, index=pd.DatetimeIndex([], tz="UTC"))
    return _merge(pd.DataFrame(columns=COLS), pd.concat(frames))


# ---------------------------------------------------------- public API ----
def get_bars(asset: AssetSpec, interval: str = "1m", days: int = 30, refresh: bool = True,
             source: str | None = None) -> pd.DataFrame:
    """Cached bars for an asset. With refresh=True the cache is topped up
    from the last cached bar to now (and backfilled if `days` reaches
    further back than the cache). Without network, the cache is returned."""
    if source is None:
        source = "coinbase" if asset.kind == "crypto" else "yahoo"
    symbol = asset.coinbase if source == "coinbase" else asset.yahoo
    if source == "coinbase" and interval != "1m":
        return resample(get_bars(asset, "1m", days, refresh, source), interval)

    cached = load_cache(source, symbol, interval)
    if not refresh:
        return _window(cached, days)
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    want_start = now - timedelta(days=days)
    new_parts = []
    try:
        if source == "coinbase":
            g = 60
            if cached.empty or cached.index[0] > want_start + timedelta(minutes=5):
                stop = cached.index[0].to_pydatetime() if not cached.empty else now
                new_parts.append(fetch_coinbase(symbol, want_start, stop, g))
            if not cached.empty:
                new_parts.append(fetch_coinbase(symbol, cached.index[-1].to_pydatetime(), now, g))
        else:
            # Yahoo can't backfill past its window, so a full refetch is just
            # "as far back as allowed"; otherwise top up from the last bar.
            if cached.empty or cached.index[0] > want_start + timedelta(days=1):
                s = want_start
            else:
                s = cached.index[-1].to_pydatetime() - timedelta(hours=1)
            new_parts.append(fetch_yahoo(symbol, interval, start=s, end=now))
    except Exception as e:  # network down: fall back to cache
        print(f"[data] refresh failed for {symbol} ({e!r}); using cache")
    merged = cached
    for p in new_parts:
        merged = _merge(merged, p)
    # drop the still-forming bar
    step = pd.Timedelta(interval.replace("m", "min"))
    merged = merged[merged.index + step <= pd.Timestamp(now)]
    if not merged.empty:
        save_cache(merged, source, symbol, interval)
    return _window(merged, days)


def _window(df: pd.DataFrame, days: int) -> pd.DataFrame:
    if df.empty:
        return df
    return df[df.index >= df.index[-1] - pd.Timedelta(days=days)]


def resample(df: pd.DataFrame, interval: str) -> pd.DataFrame:
    rule = interval.replace("m", "min")
    out = df.resample(rule, label="left", closed="left").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"})
    return out.dropna(subset=["close"])


# ------------------------------------------------------ market hours -----
def cme_globex_open_mask(idx: pd.DatetimeIndex) -> np.ndarray:
    """CME Globex metals/energy hours: Sun 18:00 ET to Fri 17:00 ET, with a
    daily 17:00-18:00 ET halt Mon-Thu. Exchange holidays are NOT modelled."""
    idx = pd.DatetimeIndex(idx).tz_convert(ET)
    dow, hr = idx.dayofweek, idx.hour  # Mon=0
    closed = ((dow == 5)                          # Saturday
              | ((dow == 6) & (hr < 18))          # Sunday before open
              | ((dow == 4) & (hr >= 17))         # Friday after close
              | ((dow <= 3) & (hr == 17)))        # daily halt
    return ~np.asarray(closed)


def cme_globex_open(ts) -> bool:
    return bool(cme_globex_open_mask(pd.DatetimeIndex([pd.Timestamp(ts)]))[0])


def gap_mask(df: pd.DataFrame, interval: str = "1m", tol: float = 1.5) -> pd.Series:
    """True where the bar does NOT directly follow the previous one (a gap:
    the daily futures halt, weekends, missing data). Returns across a gap
    are excluded from volatility estimates."""
    step = pd.Timedelta(interval.replace("m", "min"))
    d = df.index.to_series().diff()
    return (d > step * tol) | d.isna()
