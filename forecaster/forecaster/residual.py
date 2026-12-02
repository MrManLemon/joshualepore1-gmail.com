"""Do technical features beat the baseline? Out-of-sample test.

Model (an L2-penalised logistic regression on top of the baseline):

    logit p = a + b * logit(p_base) + sum_i w_i f_i + sum_i u_i f_i * sqrt(tau / 15m)

The f_i terms shift the forecast as if the feature predicted a one-off move;
the sqrt(tau) terms as if it predicted a drift that keeps going until expiry.

Controls, so any gain is attributed honestly:
  * baseline : the selected baseline from `backtest`, unchanged
  * recal    : a + b * logit(p_base) only. Any gain here is recalibration, not features.

Protocol: the same chronological 60/40 split as the baseline backtest. The
feature set and penalty are chosen on the last 25% of the training period;
the test period is scored once. Significance is a block bootstrap over
15-minute windows (all rows of a window are resampled together).
A feature model is **adopted** only if it beats both controls on test log
loss with a 95% interval that excludes zero.
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd
from scipy.optimize import minimize

from . import backtest as bt
from . import features as ft
from .baseline import TailModel

LAMBDAS = (1.0, 10.0, 100.0, 1000.0, 1e4, 1e5)


def _logit(p):
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return np.log(p / (1 - p))


def design(rows: pd.DataFrame, cols: list[str], mu=None, sd=None):
    F = rows[cols].to_numpy(dtype=float) if cols else np.zeros((len(rows), 0))
    if mu is None:
        mu, sd = np.nanmean(F, axis=0), np.nanstd(F, axis=0)
        sd = np.where(sd > 0, sd, 1.0)
    Z = np.nan_to_num((F - mu) / sd)
    Z = np.clip(Z, -5, 5)
    # trained on <= 15 minutes to expiry; never extrapolate the drift term beyond that
    g = np.sqrt(np.minimum(rows["tau"].to_numpy(), 900.0) / 900.0)[:, None]
    X = np.column_stack([np.ones(len(rows)), _logit(rows["p_base"].to_numpy()), Z, Z * g])
    return X, mu, sd


def fit(X, y, lam):
    """Logistic regression; intercept and baseline weight unpenalised."""
    n, k = X.shape
    pen = np.r_[0.0, 0.0, np.full(k - 2, lam)]

    def f(w):
        z = X @ w
        ll = np.sum(np.logaddexp(0, z) - y * z)
        p = 1 / (1 + np.exp(-z))
        return ll + 0.5 * np.sum(pen * w * w), X.T @ (p - y) + pen * w

    w0 = np.zeros(k); w0[1] = 1.0
    return minimize(f, w0, jac=True, method="L-BFGS-B").x


def predict(X, w):
    return np.clip(1 / (1 + np.exp(-(X @ w))), 1e-6, 1 - 1e-6)


def logloss(p, y):
    return -(y * np.log(p) + (1 - y) * np.log(1 - p))


def boot_diff(ll_a, ll_b, groups, n=1000, seed=0):
    """95% interval for mean(ll_a - ll_b), resampling whole windows."""
    rng = np.random.default_rng(seed)
    d = pd.Series(ll_a - ll_b).groupby(groups).agg(["sum", "size"])
    s, c = d["sum"].to_numpy(), d["size"].to_numpy()
    idx = rng.integers(0, len(s), size=(n, len(s)))
    means = s[idx].sum(1) / c[idx].sum(1)
    return float((s.sum() / c.sum())), float(np.quantile(means, 0.025)), float(np.quantile(means, 0.975))


def baseline_rows(df: pd.DataFrame, cfg: bt.Config, train_frac=0.6):
    base = bt.build_samples(df)
    cut = base["B"].quantile(train_frac)
    s = bt.attach_vol(base, df, cfg)
    z = bt.standardized_shocks(s[s["B"] <= cut])
    tail = {"normal": TailModel(), "normal_s": TailModel.fit_normal_scale(z),
            "t": TailModel.fit_t(z), "empirical": TailModel("empirical", z=z)}[cfg.dist]
    s = ft.attach(s, ft.all_features(df))
    x = bt.expand_strikes(s)
    x["p_base"] = bt.predict(x, tail)
    return x, cut


def run(df: pd.DataFrame, cfg: bt.Config, train_frac=0.6) -> dict:
    x, cut = baseline_rows(df, cfg, train_frac)
    tr, te = x[x["B"] <= cut], x[x["B"] > cut]
    vcut = tr["B"].quantile(0.75)
    fit_in, val = tr[tr["B"] <= vcut], tr[tr["B"] > vcut]
    y = lambda d: d["outcome"].to_numpy()

    candidates = {"recal": []}
    for g in ft.GROUPS:
        candidates[g] = ft.columns_for([g])
    candidates["all"] = ft.columns_for(list(ft.GROUPS))

    # 1) choose penalty per candidate, then the candidate, on inner validation
    val_scores = {}
    for name, cols in candidates.items():
        best = None
        for lam in (LAMBDAS if cols else (0.0,)):
            Xa, mu, sd = design(fit_in, cols)
            w = fit(Xa, y(fit_in), lam)
            Xv, _, _ = design(val, cols, mu, sd)
            v = float(logloss(predict(Xv, w), y(val)).mean())
            if best is None or v < best[0]:
                best = (v, lam)
        val_scores[name] = {"val_logloss": best[0], "lambda": best[1]}
    val_base = float(logloss(np.clip(val["p_base"].to_numpy(), 1e-6, 1 - 1e-6), y(val)).mean())
    feat_names = [n for n in candidates if n != "recal"]
    chosen = min(feat_names, key=lambda n: val_scores[n]["val_logloss"])

    # 2) refit every candidate on the full training period, score on test
    ll_base = logloss(np.clip(te["p_base"].to_numpy(), 1e-6, 1 - 1e-6), y(te))
    atm = (te["j"] == 0).to_numpy()
    groups = te["B"].to_numpy()
    rows, weights, preds = [], {}, {}
    for name, cols in candidates.items():
        Xa, mu, sd = design(tr, cols)
        w = fit(Xa, y(tr), val_scores[name]["lambda"])
        Xt, _, _ = design(te, cols, mu, sd)
        p = predict(Xt, w)
        ll = logloss(p, y(te))
        preds[name] = ll
        d_all = boot_diff(ll, ll_base, groups)
        d_atm = boot_diff(ll[atm], ll_base[atm], groups[atm])
        rows.append({"model": name, "lambda": val_scores[name]["lambda"],
                     "val_logloss": val_scores[name]["val_logloss"],
                     "test_logloss": float(ll.mean()), "test_atm_logloss": float(ll[atm].mean()),
                     "d_vs_base": d_all[0], "d_lo": d_all[1], "d_hi": d_all[2],
                     "d_atm_vs_base": d_atm[0], "d_atm_lo": d_atm[1], "d_atm_hi": d_atm[2],
                     "test_ece": bt.scores(p, y(te))["ece"]})
        weights[name] = {"w": w.tolist(), "cols": cols, "mu": np.asarray(mu).tolist(), "sd": np.asarray(sd).tolist()}
    res = pd.DataFrame(rows)

    d_recal = boot_diff(preds[chosen], preds["recal"], groups)
    r = res.set_index("model").loc[chosen]
    adopt = bool(r["d_hi"] < 0 and d_recal[2] < 0)

    # 3) which individual features carry weight in the all-feature model
    wa = weights["all"]
    k = len(wa["cols"])
    coef = pd.DataFrame({"feature": wa["cols"], "shift": wa["w"][2:2 + k], "drift": wa["w"][2 + k:]})
    coef["abs"] = coef["shift"].abs() + coef["drift"].abs()
    coef = coef.sort_values("abs", ascending=False).drop(columns="abs")

    return {"cut": str(cut), "val_base_logloss": val_base, "chosen": chosen, "adopt": adopt,
            "chosen_vs_recal": d_recal, "test_base_logloss": float(ll_base.mean()),
            "test_base_atm_logloss": float(ll_base[atm].mean()),
            "results": res, "weights": weights, "coef_all": coef, "n_test_windows": int(te["B"].nunique())}


def report_markdown(asset: str, cfg: bt.Config, out: dict) -> str:
    res = out["results"].copy()
    for c in ("d_vs_base", "d_lo", "d_hi", "d_atm_vs_base", "d_atm_lo", "d_atm_hi"):
        res[c] = res[c] * 1000
    res = res.rename(columns={"d_vs_base": "Δ vs base (×1e-3)", "d_lo": "lo", "d_hi": "hi",
                              "d_atm_vs_base": "Δ ATM (×1e-3)", "d_atm_lo": "ATM lo", "d_atm_hi": "ATM hi"})
    lo, hi = out["chosen_vs_recal"][1] * 1000, out["chosen_vs_recal"][2] * 1000
    lines = [f"# Technical features vs baseline: {asset}", "",
             f"Baseline: `{cfg.name}`. Train/test cut {out['cut']}; {out['n_test_windows']} test windows.", "",
             f"Chosen on inner validation: **{out['chosen']}**. Versus recalibration-only on test: "
             f"{out['chosen_vs_recal'][0]*1000:+.2f}e-3 (95% CI {lo:+.2f} to {hi:+.2f}).", "",
             f"**Adopted: {'YES' if out['adopt'] else 'NO'}**. Adoption needs the chosen model to beat both "
             "the baseline and recalibration-only on test log loss, with a 95% interval below zero.", "",
             "Negative Δ = better than baseline. Intervals are a block bootstrap over 15-minute windows.", "",
             res.to_markdown(index=False, floatfmt=".4f"), "",
             "## Largest weights in the all-features model (standardised units)", "",
             out["coef_all"].head(15).to_markdown(index=False, floatfmt=".4f"), ""]
    return "\n".join(lines)


def save(asset: str, cfg: bt.Config, out: dict, reports_dir) -> None:
    reports_dir.mkdir(parents=True, exist_ok=True)
    (reports_dir / f"features_{asset}.md").write_text(report_markdown(asset, cfg, out))
    j = {k: v for k, v in out.items() if k not in ("results", "coef_all", "weights")}
    j["baseline"] = cfg.name
    j["results"] = out["results"].to_dict(orient="records")
    j["model"] = out["weights"][out["chosen"]]
    (reports_dir / f"features_{asset}.json").write_text(json.dumps(j, indent=2, default=str))
