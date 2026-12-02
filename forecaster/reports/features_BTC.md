# Technical features vs baseline: BTC

Baseline: `close/hl480/empirical`. Train/test cut 2026-11-20 17:21:00+00:00; 1152 test windows.

Chosen on inner validation: **rsi**. Versus recalibration-only on test: -0.50e-3 (95% CI -1.03 to +0.03).

**Adopted: NO**. Adoption needs the chosen model to beat both the baseline and recalibration-only on test log loss, with a 95% interval below zero.

Negative Δ = better than baseline. Intervals are a block bootstrap over 15-minute windows.

| model     |     lambda |   val_logloss |   test_logloss |   test_atm_logloss |   Δ vs base (×1e-3) |      lo |      hi |   Δ ATM (×1e-3) |   ATM lo |   ATM hi |   test_ece |
|:----------|-----------:|--------------:|---------------:|-------------------:|--------------------:|--------:|--------:|----------------:|---------:|---------:|-----------:|
| recal     |     0.0000 |        0.2366 |         0.2086 |             0.4220 |             -0.0307 | -0.0774 |  0.0157 |          0.0339 |  -0.0775 |   0.1446 |     0.0079 |
| vwap      |  1000.0000 |        0.2362 |         0.2080 |             0.4207 |             -0.5937 | -1.0978 | -0.0669 |         -1.1836 |  -2.3947 |  -0.0493 |     0.0081 |
| ema       | 10000.0000 |        0.2362 |         0.2081 |             0.4211 |             -0.5330 | -0.9251 | -0.1347 |         -0.8754 |  -1.7346 |  -0.0111 |     0.0076 |
| rsi       |  1000.0000 |        0.2362 |         0.2081 |             0.4210 |             -0.5267 | -1.0587 |  0.0226 |         -0.9038 |  -2.0701 |   0.3175 |     0.0079 |
| atr       |     1.0000 |        0.2363 |         0.2088 |             0.4222 |              0.1657 | -0.3647 |  0.6994 |          0.2743 |  -1.1190 |   1.4541 |     0.0081 |
| bollinger | 10000.0000 |        0.2364 |         0.2083 |             0.4214 |             -0.3022 | -0.5982 | -0.0053 |         -0.4816 |  -1.1559 |   0.2196 |     0.0076 |
| momentum  | 10000.0000 |        0.2363 |         0.2081 |             0.4210 |             -0.5279 | -0.9579 | -0.0984 |         -0.8945 |  -1.8202 |   0.0748 |     0.0080 |
| all       | 10000.0000 |        0.2362 |         0.2081 |             0.4210 |             -0.5658 | -1.1398 |  0.0581 |         -0.9114 |  -2.2953 |   0.4646 |     0.0082 |

## Largest weights in the all-features model (standardised units)

| feature        |   shift |   drift |
|:---------------|--------:|--------:|
| bb_width_1m    | -0.0171 | -0.0122 |
| atr_ratio_1m   | -0.0114 | -0.0099 |
| mom5_5m        | -0.0102 | -0.0073 |
| mom3_5m        | -0.0083 | -0.0058 |
| ema9_slope_5m  | -0.0081 | -0.0051 |
| ema_spread_1m  | -0.0080 | -0.0049 |
| bb_pctb_5m     | -0.0068 | -0.0050 |
| mom15_1m       | -0.0072 | -0.0045 |
| rsi14_1m       | -0.0071 | -0.0044 |
| vwap_dist_5m   | -0.0063 | -0.0043 |
| atr_ratio_15m  |  0.0062 |  0.0039 |
| ema21_slope_1m | -0.0064 | -0.0035 |
| bb_width_15m   |  0.0052 |  0.0030 |
| mom3_1m        | -0.0049 | -0.0032 |
| atr_ratio_5m   | -0.0016 | -0.0055 |
