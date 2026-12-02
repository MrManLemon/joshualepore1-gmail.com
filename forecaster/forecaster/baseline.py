"""Baseline: zero-drift lognormal (or fat-tailed) P(settle >= strike).

Settlement is modelled as the average of the reference index over the last
`avg_secs` seconds before expiry (60s for Kalshi-style crypto contracts).
For Brownian log-price X with per-second variance s2, now t, expiry T,
tau = T - t, window a:

  tau >= a : A = mean(X over [T-a, T]) has mean X_t, var s2 * (tau - a + a/3)
  tau <  a : the part [T-a, t] is already observed (log mean m_obs), so
             mean = ((a-tau) m_obs + tau X_t) / a, var = s2 * tau^3 / (3 a^2)

Averaging cuts effective variance by s2 * 2a/3, i.e. 40s of variance, which
matters a lot in the last few minutes.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy import stats


def settle_log_moments(log_s, tau, s2, avg_secs: float = 60.0, observed_mean_log=None):
    """Mean and variance of the log settlement average. Works on scalars or
    numpy arrays."""
    a = float(avg_secs)
    log_s, s2 = np.asarray(log_s, float), np.asarray(s2, float)
    tau = np.maximum(np.asarray(tau, float), 0.0)
    if a <= 0:
        return log_s, s2 * tau
    m_obs = log_s if observed_mean_log is None else np.asarray(observed_mean_log, float)
    inside = tau < a
    mean = np.where(inside, ((a - tau) * m_obs + tau * log_s) / a, log_s)
    var = np.where(inside, s2 * tau ** 3 / (3.0 * a * a), s2 * (tau - a + a / 3.0))
    return mean, var


@dataclass
class TailModel:
    """Distribution of the standardized settlement shock z (mean 0, var 1)."""
    kind: str = "normal"          # normal | t | empirical
    nu: float = 5.0
    scale: float = 1.0            # multiplies the model sd (fitted vol correction)
    z: np.ndarray | None = field(default=None, repr=False)

    def sf(self, x: np.ndarray | float) -> np.ndarray:
        x = np.asarray(x, dtype=float) / self.scale
        if self.kind == "normal":
            return stats.norm.sf(x)
        if self.kind == "t":
            return stats.t.sf(x, self.nu)
        if self.kind == "empirical":
            zs = np.sort(self.z)
            n = len(zs)
            # fraction of z strictly above x, shrunk slightly away from 0/1
            above = n - np.searchsorted(zs, x, side="right")
            return (above + 0.5) / (n + 1.0)
        raise ValueError(self.kind)

    @staticmethod
    def fit_t(z: np.ndarray) -> "TailModel":
        z = z[np.isfinite(z)]
        nu, loc, scale = stats.t.fit(z, floc=0.0)
        return TailModel("t", nu=float(np.clip(nu, 2.1, 200)), scale=float(scale))

    @staticmethod
    def fit_normal_scale(z: np.ndarray) -> "TailModel":
        """Gaussian with sd = std(z): the baseline with one fitted vol multiplier."""
        z = z[np.isfinite(z)]
        return TailModel("normal", scale=float(np.std(z)))


def prob_above(price, strike, tau_secs, var_per_sec, avg_secs: float = 60.0,
               observed_mean_log=None, tail: TailModel | None = None, vol_mult: float = 1.0):
    """P(settlement average >= strike) under zero drift (martingale in price).
    Scalars in -> float out; arrays in -> array out."""
    tail = tail or TailModel()
    s2 = np.asarray(var_per_sec, float) * vol_mult ** 2
    mean, var = settle_log_moments(np.log(price), tau_secs, s2, avg_secs, observed_mean_log)
    mean = mean - 0.5 * var  # zero drift in price, not log price
    sd = np.sqrt(np.maximum(var, 1e-30))
    x = (np.log(strike) - mean) / sd
    p = np.where(var > 0, tail.sf(x), (mean >= np.log(strike)).astype(float))
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return float(p) if p.ndim == 0 else p
