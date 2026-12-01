"""Configuration loading: config.yaml merged over built-in defaults, plus .env keys."""
from __future__ import annotations

import copy
import os
from pathlib import Path
from typing import Any

import yaml

PROJECT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = PROJECT_DIR / "config.yaml"

FACTOR_KEYS = [
    "earnings_history",
    "stock_trend",
    "market_trend",
    "news_sentiment",
    "valuation",
    "rsi",
    "peer_earnings",
    "forward_outlook",
    "options_flow",
]

DEFAULTS: dict[str, Any] = {
    "weights": {k: 1.0 for k in FACTOR_KEYS},
    "thresholds": {"buy": 65, "hold": 45},
    "min_factors": 4,
    "earnings_date": {"warn_days": 3},
    "factors": {
        "earnings_history": {
            "quarters": 8,
            "neutral_beat_rate": 0.70,
            "neutral_surprise_pct": 3.0,
            "surprise_scale": 8.0,
            "reaction_scale": 4.0,
            "surprise_clip_pct": 50,
        },
        "stock_trend": {"slope_lookback": 20},
        "market_trend": {"vix_neutral": 18, "vix_scale": 6},
        "news_sentiment": {
            "lookback_days": 14,
            "half_life_days": 3,
            "model": "vader",
            "include_summary": False,
            "max_headlines": 100,
            "sentiment_scale": 0.35,
            "shrinkage_n": 3,
        },
        "valuation": {
            "history_years": 5,
            "pe_scale": 0.35,
            "negative_eps_score": 40,
            "range_weight_strength": 30,
        },
        "rsi": {"period": 14, "oversold": 30, "overbought": 70, "mode": "contrarian"},
        "peer_earnings": {"max_peers": 5, "season_days": 75, "overrides": {}},
        "forward_outlook": {"guidance_lookback_days": 45},
        "options_flow": {
            "horizon_days": 60,
            "max_expiries": 5,
            "min_total_volume": 500,
            "neutral_pc_volume": 0.7,
            "neutral_pc_oi": 0.8,
            "neutral_skew": 0.03,
            "unusual_min_volume": 250,
            "unusual_vol_oi_ratio": 1.5,
            "implied_move_max_days": 30,
        },
    },
    "sector_etfs": {
        "Technology": "XLK",
        "Financial Services": "XLF",
        "Healthcare": "XLV",
        "Energy": "XLE",
        "Industrials": "XLI",
        "Consumer Cyclical": "XLY",
        "Consumer Defensive": "XLP",
        "Utilities": "XLU",
        "Basic Materials": "XLB",
        "Real Estate": "XLRE",
        "Communication Services": "XLC",
    },
    "data": {
        "cache_dir": ".cache",
        "earnings_dates_limit": 60,
        "use_alphavantage_for_peers": False,
        "ttl_hours": {
            "prices": 12,
            "info": 24,
            "earnings": 24,
            "estimates": 12,
            "news_recent": 3,
            "peers": 168,
            "alphavantage": 168,
            "calendar": 12,
            "options": 4,
        },
    },
    "output": {"results_dir": "results"},
    "backtest": {
        "tickers_file": "backtest_tickers.txt",
        "days_before": 5,
        "start_date": "2016-01-01",
        "min_train_years": 2,
        "bootstrap_samples": 2000,
        "benchmark": "SPY",
    },
}


def deep_merge(base: dict, override: dict | None) -> dict:
    out = copy.deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def load_config(path: str | os.PathLike | None = None) -> dict:
    """Load config.yaml (if present) over DEFAULTS. Relative paths resolve to the project dir."""
    path = Path(path) if path else DEFAULT_CONFIG_PATH
    user_cfg: dict = {}
    if path.exists():
        with open(path, encoding="utf-8") as fh:
            user_cfg = yaml.safe_load(fh) or {}
    cfg = deep_merge(DEFAULTS, user_cfg)
    # Normalize peer overrides to upper-case tickers; YAML may give None for an empty mapping.
    overrides = cfg["factors"]["peer_earnings"].get("overrides") or {}
    cfg["factors"]["peer_earnings"]["overrides"] = {
        str(k).upper(): [str(p).upper() for p in (v or [])] for k, v in overrides.items()
    }
    base = path.parent if path.exists() else PROJECT_DIR
    cfg["_base_dir"] = str(base)
    return cfg


def resolve_path(cfg: dict, p: str) -> Path:
    q = Path(p)
    return q if q.is_absolute() else Path(cfg.get("_base_dir", PROJECT_DIR)) / q


def load_env() -> None:
    """Load .env from the project directory (and cwd) without overriding real env vars."""
    try:
        from dotenv import load_dotenv
    except ImportError:  # pragma: no cover
        return
    load_dotenv(PROJECT_DIR / ".env", override=False)
    load_dotenv(override=False)


def get_key(name: str) -> str | None:
    val = (os.environ.get(name) or "").strip()
    if not val or val.lower().startswith(("your", "<", "changeme")):
        return None
    return val
