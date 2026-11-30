"""Backtest statistics: IC, hit rates, score buckets with bootstrap CIs, walk-forward weighting."""
from __future__ import annotations

import math

import numpy as np
import pandas as pd


def spearman(x: pd.Series, y: pd.Series, min_n: int = 10) -> float:
    m = x.notna() & y.notna()
    if m.sum() < min_n:
        return float("nan")
    xr, yr = x[m].rank(), y[m].rank()
    if xr.std() == 0 or yr.std() == 0:
        return float("nan")
    return float(xr.corr(yr))


def ic_tstat(ic: float, n: int) -> float:
    if not math.isfinite(ic) or n < 3 or abs(ic) >= 1:
        return float("nan")
    return ic * math.sqrt(n - 2) / math.sqrt(1 - ic * ic)


def weighted_composite(df: pd.DataFrame, cols: list[str], weights: dict, min_factors: int = 1) -> pd.Series:
    """Row-wise weighted mean that skips NaNs and re-normalizes weights (same rule as live scoring)."""
    w = pd.Series({c: float(weights.get(c, 0) or 0) for c in cols})
    vals = df[cols]
    mask = vals.notna() & (w > 0)
    num = (vals.fillna(0) * w).where(mask, 0).sum(axis=1)
    den = (mask * w).sum(axis=1)
    out = num / den.replace(0, np.nan)
    out[mask.sum(axis=1) < min_factors] = np.nan
    return out


def bootstrap_mean_ci(x: np.ndarray, n_boot: int = 2000, alpha: float = 0.05, seed: int = 7) -> tuple[float, float]:
    x = np.asarray(x, dtype=float)
    x = x[~np.isnan(x)]
    if len(x) < 5:
        return float("nan"), float("nan")
    rng = np.random.default_rng(seed)
    means = rng.choice(x, size=(n_boot, len(x)), replace=True).mean(axis=1)
    return float(np.quantile(means, alpha / 2)), float(np.quantile(means, 1 - alpha / 2))


def bucket_label(score: float, thresholds: dict) -> str | None:
    if pd.isna(score):
        return None
    if score >= thresholds["buy"]:
        return "BUY"
    if score >= thresholds["hold"]:
        return "HOLD"
    return "AVOID"


def bucket_stats(scores: pd.Series, returns: pd.Series, thresholds: dict, n_boot: int = 2000) -> pd.DataFrame:
    """Stats per recommendation bucket and per score quintile."""
    df = pd.DataFrame({"s": scores, "r": returns}).dropna()
    rows = []
    if df.empty:
        return pd.DataFrame()
    df["rec"] = [bucket_label(s, thresholds) for s in df["s"]]
    for rec in ("BUY", "HOLD", "AVOID"):
        sub = df[df["rec"] == rec]
        rows.append(_row(f"{rec}", sub, n_boot))
    if len(df) >= 25:
        df["q"] = pd.qcut(df["s"].rank(method="first"), 5, labels=[f"Q{i}" for i in range(1, 6)])
        for q in [f"Q{i}" for i in range(1, 6)]:
            sub = df[df["q"] == q]
            label = f"{q} ({sub['s'].min():.0f}-{sub['s'].max():.0f})" if len(sub) else q
            rows.append(_row(label, sub, n_boot))
    rows.append(_row("ALL", df, n_boot))
    return pd.DataFrame(rows)


def _row(label: str, sub: pd.DataFrame, n_boot: int) -> dict:
    if sub.empty:
        return {"bucket": label, "n": 0, "mean_%": np.nan, "median_%": np.nan, "pct_up": np.nan,
                "ci95_lo": np.nan, "ci95_hi": np.nan}
    lo, hi = bootstrap_mean_ci(sub["r"].values, n_boot)
    return {
        "bucket": label,
        "n": int(len(sub)),
        "mean_%": float(sub["r"].mean()),
        "median_%": float(sub["r"].median()),
        "pct_up": float((sub["r"] > 0).mean() * 100),
        "ci95_lo": lo,
        "ci95_hi": hi,
    }


def directional_hit_rate(scores: pd.Series, returns: pd.Series, neutral: float = 50.0) -> tuple[float, int]:
    """Share of events where sign(score - neutral) == sign(return). Neutral scores are skipped."""
    df = pd.DataFrame({"s": scores, "r": returns}).dropna()
    df = df[(df["s"] != neutral) & (df["r"] != 0)]
    if df.empty:
        return float("nan"), 0
    hits = ((df["s"] > neutral) == (df["r"] > 0)).mean()
    return float(hits * 100), int(len(df))


def recommendation_hit_rate(scores: pd.Series, returns: pd.Series, thresholds: dict) -> dict:
    """BUY hit = return > 0; AVOID hit = return < 0."""
    df = pd.DataFrame({"s": scores, "r": returns}).dropna()
    buy = df[df["s"] >= thresholds["buy"]]
    avoid = df[df["s"] < thresholds["hold"]]
    hits = (buy["r"] > 0).sum() + (avoid["r"] < 0).sum()
    n = len(buy) + len(avoid)
    return {
        "buy_hit_%": float((buy["r"] > 0).mean() * 100) if len(buy) else float("nan"),
        "buy_n": int(len(buy)),
        "avoid_hit_%": float((avoid["r"] < 0).mean() * 100) if len(avoid) else float("nan"),
        "avoid_n": int(len(avoid)),
        "combined_hit_%": float(hits / n * 100) if n else float("nan"),
        "base_rate_up_%": float((df["r"] > 0).mean() * 100) if len(df) else float("nan"),
    }


def tercile_spread(scores: pd.Series, returns: pd.Series) -> float:
    """Mean return of top-third scores minus bottom-third."""
    df = pd.DataFrame({"s": scores, "r": returns}).dropna()
    if len(df) < 15:
        return float("nan")
    lo_q, hi_q = df["s"].quantile([1 / 3, 2 / 3])
    top, bot = df[df["s"] > hi_q]["r"], df[df["s"] <= lo_q]["r"]
    if top.empty or bot.empty:
        return float("nan")
    return float(top.mean() - bot.mean())


def signal_summary(df: pd.DataFrame, cols: dict[str, str], ret_cols: dict[str, str]) -> pd.DataFrame:
    """One row per signal (label -> column): IC, t-stat, directional hit, tercile spread for each horizon."""
    rows = []
    for label, col in cols.items():
        row = {"signal": label, "n": int(df[col].notna().sum())}
        for h, rc in ret_cols.items():
            ic = spearman(df[col], df[rc])
            n = int((df[col].notna() & df[rc].notna()).sum())
            hit, _ = directional_hit_rate(df[col], df[rc])
            row[f"IC_{h}"] = ic
            row[f"t_{h}"] = ic_tstat(ic, n)
            row[f"hit%_{h}"] = hit
            row[f"spread%_{h}"] = tercile_spread(df[col], df[rc])
        rows.append(row)
    return pd.DataFrame(rows)


def walk_forward(
    df: pd.DataFrame,
    factor_cols: list[str],
    base_weights: dict,
    ret_col: str,
    min_train_years: int = 2,
    min_factors: int = 3,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Expanding-window walk-forward.

    For each test year Y: training = events whose *exit* date is before Jan 1 of Y (so
    every training return was fully realized before the test period starts). Per-factor
    Spearman IC is measured on training data; IC-weights = max(IC, 0) (equal if all <= 0).
    Both an equal-weight and an IC-weighted composite are then computed on year Y.

    Returns (out-of-sample events with composite columns, per-fold weights table).
    """
    df = df.copy()
    df["year"] = pd.to_datetime(df["entry_date"]).dt.year
    years = sorted(df["year"].unique())
    if len(years) <= min_train_years:
        return pd.DataFrame(), pd.DataFrame()
    first_year = years[0]
    oos_parts, folds = [], []
    for y in years:
        if y < first_year + min_train_years:
            continue
        cutoff = pd.Timestamp(int(y), 1, 1)
        train = df[pd.to_datetime(df["exit_date"]) < cutoff]
        test = df[df["year"] == y].copy()
        if train.empty or test.empty:
            continue
        ics = {c: spearman(train[c], train[ret_col]) for c in factor_cols}
        raw = {c: max(0.0, v) if math.isfinite(v) else 0.0 for c, v in ics.items()}
        ic_w = raw if sum(raw.values()) > 0 else {c: 1.0 for c in factor_cols}
        test["composite_eq"] = weighted_composite(test, factor_cols, base_weights, min_factors)
        test["composite_ic_raw"] = weighted_composite(test, factor_cols, ic_w, 1)
        # IC-weighted scores can be compressed around 50; rescale with the TRAIN distribution
        # so they are comparable with the 65/45 thresholds without peeking at test data.
        train_ic = weighted_composite(train, factor_cols, ic_w, 1)
        mu, sd = train_ic.mean(), train_ic.std()
        eq_train = weighted_composite(train, factor_cols, base_weights, min_factors)
        mu_eq, sd_eq = eq_train.mean(), eq_train.std()
        if sd and sd > 0 and sd_eq and sd_eq > 0:
            test["composite_ic"] = mu_eq + (test["composite_ic_raw"] - mu) / sd * sd_eq
        else:
            test["composite_ic"] = test["composite_ic_raw"]
        test.loc[test["composite_eq"].isna(), "composite_ic"] = np.nan
        oos_parts.append(test)
        folds.append({"test_year": int(y), "n_train": len(train), "n_test": len(test),
                      **{f"IC_{c}": ics[c] for c in factor_cols},
                      **{f"w_{c}": ic_w[c] / sum(ic_w.values()) for c in factor_cols}})
    oos = pd.concat(oos_parts, ignore_index=True) if oos_parts else pd.DataFrame()
    return oos, pd.DataFrame(folds)
