# Technical features vs baseline: WTI

Baseline: `close/hl480/empirical`. Train/test cut 2026-11-19 10:30:00+00:00; 658 test windows.

Chosen on inner validation: **bollinger**. Versus recalibration-only on test: +0.37e-3 (95% CI -0.64 to +1.41).

**Adopted: NO**. Adoption needs the chosen model to beat both the baseline and recalibration-only on test log loss, with a 95% interval below zero.

Negative Δ = better than baseline. Intervals are a block bootstrap over 15-minute windows.

| model     |    lambda |   val_logloss |   test_logloss |   test_atm_logloss |   Δ vs base (×1e-3) |      lo |     hi |   Δ ATM (×1e-3) |   ATM lo |   ATM hi |   test_ece |
|:----------|----------:|--------------:|---------------:|-------------------:|--------------------:|--------:|-------:|----------------:|---------:|---------:|-----------:|
| recal     |    0.0000 |        0.2290 |         0.2363 |             0.3990 |              0.0184 | -0.1784 | 0.2079 |          0.3104 |  -0.1782 |   0.7810 |     0.0091 |
| vwap      |    1.0000 |        0.2287 |         0.2369 |             0.3997 |              0.5552 | -0.3167 | 1.4621 |          1.0379 |  -1.1230 |   3.1574 |     0.0099 |
| ema       |    1.0000 |        0.2287 |         0.2368 |             0.3988 |              0.4346 | -0.6820 | 1.6330 |          0.1506 |  -2.6723 |   2.9625 |     0.0092 |
| rsi       |    1.0000 |        0.2286 |         0.2373 |             0.4011 |              0.9663 |  0.0421 | 1.9394 |          2.3977 |  -0.0977 |   5.0068 |     0.0087 |
| atr       |  100.0000 |        0.2287 |         0.2371 |             0.4004 |              0.7603 |  0.0569 | 1.4270 |          1.7286 |  -0.1734 |   3.7733 |     0.0095 |
| bollinger |    1.0000 |        0.2284 |         0.2367 |             0.4010 |              0.3921 | -0.5888 | 1.4174 |          2.3274 |  -0.3541 |   4.9271 |     0.0103 |
| momentum  |  100.0000 |        0.2290 |         0.2366 |             0.3985 |              0.2315 | -0.7172 | 1.1542 |         -0.1906 |  -2.7506 |   2.2450 |     0.0078 |
| all       | 1000.0000 |        0.2290 |         0.2366 |             0.3985 |              0.2708 | -0.6717 | 1.1780 |         -0.1925 |  -2.5925 |   2.0608 |     0.0094 |

## Largest weights in the all-features model (standardised units)

| feature        |   shift |   drift |
|:---------------|--------:|--------:|
| bb_width_1m    | -0.0222 | -0.0460 |
| vwap_dist_5m   | -0.0415 | -0.0226 |
| bb_pctb_1m     |  0.0253 |  0.0330 |
| mom1_5m        | -0.0471 | -0.0099 |
| atr_ratio_5m   |  0.0407 |  0.0153 |
| atr_ratio_15m  | -0.0289 | -0.0257 |
| bb_pctb_15m    |  0.0231 |  0.0229 |
| ema_spread_1m  |  0.0217 |  0.0214 |
| rsi14_1m       |  0.0158 |  0.0241 |
| rsi14_15m      |  0.0167 |  0.0208 |
| rsi14_5m       | -0.0247 | -0.0094 |
| atr_ratio_1m   |  0.0253 | -0.0065 |
| mom5_1m        | -0.0226 |  0.0071 |
| ema9_slope_15m | -0.0202 | -0.0081 |
| vwap_dist_1m   | -0.0245 | -0.0030 |
