"""Calibration backtest for the baseline on synthetic 15-minute contracts.

There's no free history of Robinhood contract prices, so this measures
**calibration** (is P=0.7 right 70% of the time?), not trading P&L.

Construction, from 1-minute bars:
  * windows [B, E) on every 15-minute boundary, E = B + 15m
  * the 60-second index average over a minute is proxied by the bar's
    typical price (O+H+L+C)/4
  * the at-the-money strike K0 = average over the minute before B (how the
    Robinhood "target" appears to be set); extra strikes at
    K0 * exp(j * sigma_15m) for j in STRIKE_GRID test other moneyness
  * outcome = average over the minute before E >= strike
  * decision times t = B + k minutes for k in DECISION_MINUTES, using only
    bars that closed by t
Windows with any missing minute (futures halts, weekends, gaps) are dropped.
"""
from __future__ import annotations

import itertools
import json
from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd

from .baseline import TailModel, prob_above, settle_log_moments
from .vol import per_second_variance

WINDOW_MIN = 15
DECISION_MINUTES = (0, 5, 10, 12, 14)   # tau = 15, 10, 5, 3, 1 minutes
STRIKE_GRID = (-1.5, -0.75, 0.0, 0.75, 1.5)
AVG_SECS = 60


@dataclass(frozen=True)
class Config:
    method: str = "gk"
    halflife: float = 30
    dist: str = "normal"

    @property
    def name(self) -> str:
        return f"{self.method}/hl{self.halflife:g}/{self.dist}"


def _minute_grid(df: pd.DataFrame) -> pd.DataFrame:
    full = pd.date_range(df.index[0].floor("min"), df.index[-1], freq="1min", tz="UTC")
    return df.reindex(full)


def build_samples(df: pd.DataFrame) -> pd.DataFrame:
    """One row per (window, decision minute, strike) with everything except
    volatility. Columns: B, k, tau, price, strike, j, settle_log, outcome."""
    g = _minute_grid(df)
    typ = (g["open"] + g["high"] + g["low"] + g["close"]) / 4.0
    close = g["close"]
    idx = g.index
    starts = idx[(idx.minute % WINDOW_MIN == 0)]
    pos = {t: i for i, t in enumerate(idx)}
    rows = []
    for B in starts:
        i = pos[B]
        if i < 1 or i + WINDOW_MIN > len(idx):
            continue
        seg = typ.iloc[i - 1:i + WINDOW_MIN]
        if seg.isna().any():
            continue
        k0 = typ.iloc[i - 1]
        settle = typ.iloc[i + WINDOW_MIN - 1]
        for k in DECISION_MINUTES:
            # bar [B+k-1, B+k) is the latest closed bar at t=B+k; at k=0 that's the strike minute
            p = close.iloc[i + k - 1]
            rows.append((B, k, (WINDOW_MIN - k) * 60.0, p, k0, np.log(settle), idx[i + k - 1]))
    s = pd.DataFrame(rows, columns=["B", "k", "tau", "price", "k0", "settle_log", "vol_at"])
    return s


def attach_vol(samples: pd.DataFrame, df: pd.DataFrame, cfg: Config) -> pd.DataFrame:
    v = per_second_variance(df, cfg.method, cfg.halflife)
    s = samples.copy()
    s["s2"] = v.reindex(s["vol_at"]).to_numpy()
    s["s2_open"] = v.reindex(s["B"] - pd.Timedelta(minutes=1)).to_numpy()
    return s.dropna(subset=["s2", "s2_open"])


def expand_strikes(s: pd.DataFrame) -> pd.DataFrame:
    out = []
    sd15 = np.sqrt(s["s2_open"] * WINDOW_MIN * 60)
    for j in STRIKE_GRID:
        t = s.copy()
        t["j"] = j
        t["strike"] = t["k0"] * np.exp(j * sd15)
        out.append(t)
    r = pd.concat(out, ignore_index=True)
    r["outcome"] = (r["settle_log"] >= np.log(r["strike"])).astype(int)
    return r


def standardized_shocks(s: pd.DataFrame) -> np.ndarray:
    """z = (log settle - E) / sd under the Gaussian model (strike-free)."""
    m, v = settle_log_moments(np.log(s["price"].to_numpy()), s["tau"].to_numpy(), s["s2"].to_numpy(), AVG_SECS)
    with np.errstate(divide="ignore", invalid="ignore"):
        z = (s["settle_log"].to_numpy() - (m - 0.5 * v)) / np.sqrt(v)
    return z[np.isfinite(z)]


def predict(s: pd.DataFrame, tail: TailModel) -> np.ndarray:
    return np.asarray(prob_above(s["price"].to_numpy(), s["strike"].to_numpy(), s["tau"].to_numpy(),
                                 s["s2"].to_numpy(), AVG_SECS, tail=tail))


def scores(p: np.ndarray, y: np.ndarray) -> dict:
    p = np.clip(p, 1e-6, 1 - 1e-6)
    ll = float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))
    brier = float(np.mean((p - y) ** 2))
    bins = np.clip((p * 10).astype(int), 0, 9)
    ece = 0.0
    for b in range(10):
        m = bins == b
        if m.any():
            ece += m.mean() * abs(p[m].mean() - y[m].mean())
    return {"logloss": ll, "brier": brier, "ece": float(ece), "n": int(len(y))}


def calibration_table(p: np.ndarray, y: np.ndarray, nbins: int = 10) -> pd.DataFrame:
    bins = np.clip((p * nbins).astype(int), 0, nbins - 1)
    t = pd.DataFrame({"bin": bins, "p": p, "y": y}).groupby("bin").agg(
        n=("y", "size"), mean_pred=("p", "mean"), freq=("y", "mean"))
    t["se"] = np.sqrt(t["freq"] * (1 - t["freq"]) / t["n"])
    t.index = [f"{b/nbins:.1f}-{(b+1)/nbins:.1f}" for b in t.index]
    return t


def run(df: pd.DataFrame, train_frac: float = 0.6, select_on: str = "train_logloss",
        methods=("close", "parkinson", "gk"), halflives=(15, 30, 60, 120, 240, 480),
        dists=("normal", "normal_s", "t", "empirical")) -> dict:
    base = build_samples(df)
    if base.empty:
        raise ValueError("no complete 15-minute windows in data")
    cut = base["B"].quantile(train_frac)
    results, preds = [], {}
    for method, hl in itertools.product(methods, halflives):
        s = attach_vol(base, df, Config(method, hl))
        tr, te = s[s["B"] <= cut], s[s["B"] > cut]
        z = standardized_shocks(tr)
        tr_x, te_x = expand_strikes(tr), expand_strikes(te)
        for dist in dists:
            tail = {"normal": TailModel(), "normal_s": TailModel.fit_normal_scale(z),
                    "t": TailModel.fit_t(z), "empirical": TailModel("empirical", z=z)}[dist]
            cfg = Config(method, hl, dist)
            p_tr, p_te = predict(tr_x, tail), predict(te_x, tail)
            r = {"config": cfg.name, **asdict(cfg),
                 "nu": tail.nu if dist == "t" else None, "scale": tail.scale,
                 "z_std_train": float(np.std(z)),
                 **{f"train_{k}": v for k, v in scores(p_tr, tr_x["outcome"].to_numpy()).items()},
                 **{f"test_{k}": v for k, v in scores(p_te, te_x["outcome"].to_numpy()).items()}}
            atm_tr = (tr_x["j"] == 0).to_numpy()
            r.update({f"train_atm_{k}": v for k, v in scores(p_tr[atm_tr], tr_x["outcome"].to_numpy()[atm_tr]).items()})
            atm = (te_x["j"] == 0).to_numpy()
            r.update({f"test_atm_{k}": v for k, v in scores(p_te[atm], te_x["outcome"].to_numpy()[atm]).items()})
            results.append(r)
            preds[cfg.name] = (te_x, p_te)
    res = pd.DataFrame(results).sort_values(select_on).reset_index(drop=True)
    best = res.iloc[0]["config"]
    ref = "close/hl30/normal" if "close/hl30/normal" in preds else res.iloc[-1]["config"]
    te_x, p_best = preds[best]
    by_tau = {}
    for tau, m in te_x.groupby("tau").groups.items():
        m = te_x.index.get_indexer(m)
        by_tau[int(tau // 60)] = {
            "best": scores(p_best[m], te_x["outcome"].to_numpy()[m]),
            "reference": scores(preds[ref][1][m], preds[ref][0]["outcome"].to_numpy()[m]),
        }
    return {
        "data": {"start": str(df.index[0]), "end": str(df.index[-1]), "bars": int(len(df)),
                 "windows": int(base["B"].nunique()), "train_cut": str(cut)},
        "results": res,
        "best": best, "select_on": select_on,
        "reference": ref,
        "calibration_best": calibration_table(p_best, te_x["outcome"].to_numpy()),
        "calibration_best_atm": calibration_table(p_best[(te_x["j"] == 0).to_numpy()],
                                                  te_x["outcome"].to_numpy()[(te_x["j"] == 0).to_numpy()]),
        "calibration_reference": calibration_table(preds[ref][1], preds[ref][0]["outcome"].to_numpy()),
        "by_tau_minutes": by_tau,
    }


def report_markdown(asset: str, out: dict) -> str:
    r = out["results"]
    cols = ["config", "z_std_train", "scale", "nu", "train_atm_logloss", "test_atm_logloss", "test_atm_ece",
            "train_logloss", "test_logloss", "test_ece", "test_n"]
    lines = [f"# Baseline calibration backtest: {asset}", "",
             f"Data: {out['data']['start']} to {out['data']['end']} ({out['data']['bars']} 1m bars, "
             f"{out['data']['windows']} complete 15m windows). Train/test cut: {out['data']['train_cut']}.", "",
             f"Selected on **{out['select_on']}**: `{out['best']}`. Reference: `{out['reference']}`.", "",
             "ATM = strike set to the index average in the minute before the window opens (how Robinhood's 15-min "
             "target appears to be set). The all-strike columns add synthetic strikes at "
             f"{list(STRIKE_GRID)} x the 15-min sd.", "",
             "`z_std_train` > 1 means the vol estimate is too low (overconfident); < 1 means too high.", "",
             r[cols].to_markdown(index=False, floatfmt=".4f"), "",
             "## Test-set calibration (selected config, all strikes)", "",
             out["calibration_best"].to_markdown(floatfmt=".3f"), "",
             "## Test-set calibration (selected config, at-the-money strike only)", "",
             out["calibration_best_atm"].to_markdown(floatfmt=".3f"), "",
             "## By minutes to expiry (test)", "",
             "| min left | best logloss | ref logloss | best ECE | ref ECE | n |", "|---|---|---|---|---|---|"]
    for m, d in sorted(out["by_tau_minutes"].items(), reverse=True):
        lines.append(f"| {m} | {d['best']['logloss']:.4f} | {d['reference']['logloss']:.4f} | "
                     f"{d['best']['ece']:.4f} | {d['reference']['ece']:.4f} | {d['best']['n']} |")
    return "\n".join(lines) + "\n"


def save(asset: str, out: dict, reports_dir) -> None:
    reports_dir.mkdir(parents=True, exist_ok=True)
    (reports_dir / f"baseline_{asset}.md").write_text(report_markdown(asset, out))
    summary = {k: v for k, v in out.items() if k in ("data", "best", "select_on", "reference", "by_tau_minutes")}
    summary["results"] = out["results"].to_dict(orient="records")
    (reports_dir / f"baseline_{asset}.json").write_text(json.dumps(summary, indent=2, default=str))
