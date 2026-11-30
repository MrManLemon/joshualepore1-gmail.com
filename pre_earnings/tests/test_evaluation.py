import numpy as np
import pandas as pd
import pytest

from core.evaluation import (
    bucket_stats,
    directional_hit_rate,
    recommendation_hit_rate,
    spearman,
    walk_forward,
    weighted_composite,
)

TH = {"buy": 65, "hold": 45}


def test_spearman_perfect_and_small_n():
    x = pd.Series(range(20), dtype=float)
    assert spearman(x, x * 3) == pytest.approx(1.0)
    assert np.isnan(spearman(x[:5], x[:5]))


def test_weighted_composite_renormalizes():
    df = pd.DataFrame({"a": [80, 80], "b": [40, np.nan]})
    out = weighted_composite(df, ["a", "b"], {"a": 1, "b": 1})
    assert out.tolist() == [60, 80]
    assert np.isnan(weighted_composite(df, ["a", "b"], {"a": 1, "b": 1}, min_factors=2).iloc[1])


def test_hit_rates():
    s = pd.Series([80, 70, 30, 20, 50])
    r = pd.Series([1.0, -1.0, -2.0, -3.0, 5.0])
    hr = recommendation_hit_rate(s, r, TH)
    assert hr["buy_hit_%"] == 50 and hr["avoid_hit_%"] == 100 and hr["buy_n"] == 2
    hit, n = directional_hit_rate(s, r)
    assert n == 4 and hit == 75


def test_bucket_stats_shape():
    rng = np.random.default_rng(0)
    s = pd.Series(rng.uniform(20, 90, 200))
    r = pd.Series((s - 50) / 10 + rng.normal(0, 1, 200))
    out = bucket_stats(s, r, TH, n_boot=200)
    assert set(["BUY", "HOLD", "AVOID", "ALL"]) <= set(out["bucket"])
    buy = out[out.bucket == "BUY"].iloc[0]
    avoid = out[out.bucket == "AVOID"].iloc[0]
    assert buy["mean_%"] > avoid["mean_%"]


def test_walk_forward_learns_from_past_only():
    rng = np.random.default_rng(1)
    rows = []
    for y in range(2016, 2024):
        for _ in range(60):
            good, noise = rng.uniform(0, 100), rng.uniform(0, 100)
            d = pd.Timestamp(y, 3, 1) + pd.Timedelta(days=int(rng.integers(0, 250)))
            rows.append({"entry_date": d, "exit_date": d + pd.Timedelta(days=10), "good": good, "noise": noise,
                         "xret_5d": (good - 50) / 20 + rng.normal(0, 1)})
    df = pd.DataFrame(rows)
    oos, folds = walk_forward(df, ["good", "noise"], {"good": 1, "noise": 1}, "xret_5d", min_train_years=2, min_factors=1)
    assert oos["year"].min() == 2018
    assert (folds["w_good"] > folds["w_noise"]).all()
    assert (folds["n_train"].diff().dropna() > 0).all()  # expanding window
    assert spearman(oos["composite_ic"], oos["xret_5d"]) > spearman(oos["composite_eq"], oos["xret_5d"])
