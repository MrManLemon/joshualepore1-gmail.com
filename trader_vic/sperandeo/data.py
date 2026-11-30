"""Data access: yfinance daily OHLCV, optional FRED macro series, CSV input
and a synthetic generator for offline demos and tests."""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

OHLCV = ["Open", "High", "Low", "Close", "Volume"]


def _clean(df: pd.DataFrame) -> pd.DataFrame:
    if isinstance(df.columns, pd.MultiIndex):
        # yfinance >= 0.2.5x returns (field, ticker) columns even for one ticker
        df = df.copy()
        df.columns = df.columns.get_level_values(0)
    df = df.rename(columns=str.title)
    if "Adj Close" in df.columns and "Close" not in df.columns:
        df = df.rename(columns={"Adj Close": "Close"})
    missing = [c for c in ["Open", "High", "Low", "Close"] if c not in df.columns]
    if missing:
        raise ValueError(f"data is missing columns {missing}")
    if "Volume" not in df.columns:
        df["Volume"] = 0.0
    df = df[OHLCV].astype(float).dropna(subset=["Open", "High", "Low", "Close"])
    idx = pd.DatetimeIndex(df.index)
    if idx.tz is not None:
        idx = idx.tz_localize(None)
    df.index = idx.normalize()
    df = df[~df.index.duplicated(keep="last")].sort_index()
    return df


def fetch_ohlcv(ticker: str, start: str | None = "2000-01-01", end: str | None = None,
                cache_dir: str | Path | None = None, auto_adjust: bool = True) -> pd.DataFrame:
    """Daily OHLCV from Yahoo Finance via yfinance (split/dividend adjusted)."""
    cache = None
    if cache_dir:
        cache = Path(cache_dir) / f"{ticker.replace('^', '_')}_{start}_{end}.csv"
        if cache.exists() and (pd.Timestamp.now() - pd.Timestamp(cache.stat().st_mtime, unit="s")) < pd.Timedelta(hours=12):
            return load_csv(cache)
    import yfinance as yf

    raw = yf.download(ticker, start=start, end=end, interval="1d", auto_adjust=auto_adjust,
                      progress=False, threads=False)
    if raw is None or raw.empty:
        raise RuntimeError(f"no data returned for {ticker!r} (bad ticker, or Yahoo unreachable)")
    df = _clean(raw)
    if cache is not None:
        cache.parent.mkdir(parents=True, exist_ok=True)
        df.to_csv(cache)
    return df


def load_csv(path: str | Path) -> pd.DataFrame:
    """CSV with a date column/index and Open/High/Low/Close[/Volume]."""
    df = pd.read_csv(path)
    date_col = next((c for c in df.columns if c.lower() in ("date", "datetime", "timestamp", "unnamed: 0")), df.columns[0])
    df[date_col] = pd.to_datetime(df[date_col])
    return _clean(df.set_index(date_col))


def fetch_fred(series: list[str], start: str = "2000-01-01") -> pd.DataFrame:
    """FRED series (e.g. FEDFUNDS, M2SL) via pandas-datareader, falling back to
    FRED's public CSV endpoint if pandas-datareader fails (it is lightly
    maintained and can lag new pandas releases)."""
    try:
        import pandas_datareader.data as web

        return web.DataReader(series, "fred", start)
    except Exception:  # noqa: BLE001
        frames = []
        for s in series:
            url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={s}&cosd={start}"
            f = pd.read_csv(url, na_values=".")
            f = f.set_index(pd.to_datetime(f.iloc[:, 0])).iloc[:, 1:]
            f.columns = [s]
            frames.append(f)
        return pd.concat(frames, axis=1)


def synthetic_ohlcv(n: int = 1500, seed: int = 7, start: str = "2018-01-01",
                    drift: float = 0.0003, vol: float = 0.015, regimes: int = 6, s0: float = 100.0) -> pd.DataFrame:
    """Random-walk OHLCV with alternating bull/bear drift regimes, so the
    trend logic has real swings to chew on when no network is available."""
    rng = np.random.default_rng(seed)
    bounds = np.sort(rng.choice(np.arange(60, n - 60), size=max(regimes - 1, 0), replace=False))
    mu = np.empty(n)
    sign = 1.0
    prev = 0
    for b in list(bounds) + [n]:
        mu[prev:b] = sign * abs(drift) * rng.uniform(1.5, 4.0)
        sign *= -1
        prev = b
    rets = mu + vol * rng.standard_normal(n)
    close = s0 * np.exp(np.cumsum(rets))
    open_ = np.concatenate([[s0], close[:-1]]) * np.exp(vol * 0.2 * rng.standard_normal(n))
    span = np.abs(rng.normal(0, vol * 0.6, n)) * close
    high = np.maximum(open_, close) + span * rng.uniform(0.2, 1.0, n)
    low = np.minimum(open_, close) - span * rng.uniform(0.2, 1.0, n)
    idx = pd.bdate_range(start, periods=n)
    vol_ = rng.integers(1_000_000, 5_000_000, n).astype(float)
    return pd.DataFrame({"Open": open_, "High": high, "Low": low, "Close": close, "Volume": vol_}, index=idx)
