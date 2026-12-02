import numpy as np
import pandas as pd
import pytest

from forecaster import backtest as bt
from forecaster.baseline import TailModel, prob_above, settle_log_moments
from forecaster.data import cme_globex_open, gap_mask, resample
from forecaster.decide import decide, fee_per_contract


def test_averaging_variance_matches_monte_carlo():
    rng = np.random.default_rng(0)
    s2, tau, a, dt = 1e-8, 300.0, 60.0, 1.0
    n = int(tau / dt)
    paths = np.cumsum(rng.normal(0, np.sqrt(s2 * dt), size=(20000, n)), axis=1)
    avg = paths[:, -int(a / dt):].mean(axis=1)
    _, var = settle_log_moments(0.0, tau, s2, a)
    assert np.var(avg) == pytest.approx(float(var), rel=0.05)


def test_averaging_inside_window_uses_observed_part():
    mean, var = settle_log_moments(np.log(100.0), 30.0, 1e-8, 60.0, observed_mean_log=np.log(99.0))
    assert np.exp(mean) == pytest.approx(99.5, rel=1e-3)  # half observed, half at current price
    assert var == pytest.approx(1e-8 * 30 ** 3 / (3 * 60 ** 2))


def test_prob_above_atm_is_about_half_and_monotone():
    p_atm = prob_above(100.0, 100.0, 600, 1e-8)
    assert 0.49 < p_atm < 0.5  # tiny negative log drift
    ps = prob_above(np.full(5, 100.0), np.array([99, 99.5, 100, 100.5, 101.0]), np.full(5, 600.0), np.full(5, 1e-7))
    assert np.all(np.diff(ps) < 0)


def test_tails_agree_near_center_and_t_is_fatter():
    t = TailModel("t", nu=4, scale=np.sqrt(0.5))  # unit-variance t(4)
    assert t.sf(0.0) == pytest.approx(0.5)
    assert t.sf(4.0) > TailModel().sf(4.0)
    emp = TailModel("empirical", z=np.random.default_rng(1).normal(size=50000))
    assert emp.sf(1.0) == pytest.approx(TailModel().sf(1.0), abs=0.01)


def test_fees_and_decision():
    assert fee_per_contract(0.5, "flat") == pytest.approx(0.02)
    assert fee_per_contract(0.5, "kalshi") == pytest.approx(0.01 + 0.02)  # ceil(1.75c)=2c
    d = decide(0.60, 50)
    assert d.action == "YES" and d.ev_yes == pytest.approx(0.08)
    assert decide(0.40, 50).action == "NO"
    assert decide(0.52, 50).action == "NO TRADE"
    assert decide(0.9, 50, blocked_reason="closed").action == "NO TRADE"


def test_cme_hours():
    assert cme_globex_open("2026-12-02 15:00:00+00:00")        # Wed 10:00 ET
    assert not cme_globex_open("2026-12-02 22:30:00+00:00")    # Wed 17:30 ET halt
    assert not cme_globex_open("2026-12-05 15:00:00+00:00")    # Saturday
    assert cme_globex_open("2026-12-06 23:30:00+00:00")        # Sun 18:30 ET


def _gbm(n=20000, sigma_per_min=0.0008, seed=0):
    rng = np.random.default_rng(seed)
    idx = pd.date_range("2026-01-01", periods=n, freq="1min", tz="UTC")
    # simulate 10 sub-steps per minute so high/low are meaningful
    steps = rng.normal(0, sigma_per_min / np.sqrt(10), size=(n, 10))
    lp = np.log(100.0) + np.cumsum(steps.ravel()).reshape(n, 10)
    prev = np.concatenate([[np.log(100.0)], lp[:-1, -1]])
    o, c = np.exp(prev), np.exp(lp[:, -1])
    h = np.maximum(np.exp(lp.max(axis=1)), np.maximum(o, c))
    lo = np.minimum(np.exp(lp.min(axis=1)), np.minimum(o, c))
    return pd.DataFrame({"open": o, "high": h, "low": lo, "close": c, "volume": 1.0}, index=idx)


def test_gaps_and_resample():
    df = _gbm(100)
    df2 = df.drop(df.index[50:60])
    assert gap_mask(df2).sum() == 2  # first row + the gap
    r = resample(df, "15m")
    assert r["high"].iloc[0] == df["high"].iloc[:15].max()


def test_backtest_on_gbm_is_calibrated():
    df = _gbm()
    out = bt.run(df, methods=("close",), halflives=(60,), dists=("normal",))
    row = out["results"].iloc[0]
    assert abs(row["z_std_train"] - 1) < 0.08
    assert row["test_ece"] < 0.03


def test_features_have_no_lookahead():
    from forecaster.features import all_features
    df = _gbm(3000)
    full = all_features(df)
    cut = df.index[2000]
    part = all_features(df[df.index < cut])
    common = part.index[part.index <= cut]
    a, b = full.loc[common].iloc[-300:], part.loc[common].iloc[-300:]
    pd.testing.assert_frame_equal(a, b, check_exact=False, rtol=1e-9)
    # availability time is after the bar closes
    assert full.index[0] == df.index[0] + pd.Timedelta(minutes=1)


def test_feature_model_not_adopted_on_random_walk():
    from forecaster import residual
    out = residual.run(_gbm(20000, seed=3), bt.Config("close", 60, "normal"))
    assert not out["adopt"]
