# Technical features vs baseline: XRP

Baseline: `close/hl480/empirical`. Train/test cut 2026-11-20 17:15:00+00:00; 1151 test windows.

Chosen on inner validation: **all**. Versus recalibration-only on test: -0.32e-3 (95% CI -1.02 to +0.53).

**Adopted: NO**. Adoption needs the chosen model to beat both the baseline and recalibration-only on test log loss, with a 95% interval below zero.

Negative Δ = better than baseline. Intervals are a block bootstrap over 15-minute windows.

| model     |     lambda |   val_logloss |   test_logloss |   test_atm_logloss |   Δ vs base (×1e-3) |      lo |      hi |   Δ ATM (×1e-3) |   ATM lo |   ATM hi |   test_ece |
|:----------|-----------:|--------------:|---------------:|-------------------:|--------------------:|--------:|--------:|----------------:|---------:|---------:|-----------:|
| recal     |     0.0000 |        0.2314 |         0.2096 |             0.4133 |             -0.0539 | -0.0829 | -0.0243 |         -0.0543 |  -0.1074 |  -0.0022 |     0.0087 |
| vwap      |  1000.0000 |        0.2306 |         0.2090 |             0.4120 |             -0.6480 | -1.3723 |  0.1838 |         -1.2756 |  -2.9451 |   0.4987 |     0.0079 |
| ema       |  1000.0000 |        0.2305 |         0.2092 |             0.4124 |             -0.4568 | -1.1457 |  0.3690 |         -0.9562 |  -2.6066 |   0.7208 |     0.0083 |
| rsi       |   100.0000 |        0.2304 |         0.2092 |             0.4125 |             -0.4742 | -1.1795 |  0.3632 |         -0.8196 |  -2.4823 |   0.8385 |     0.0080 |
| atr       | 10000.0000 |        0.2314 |         0.2096 |             0.4133 |             -0.0195 | -0.1723 |  0.1339 |          0.0220 |  -0.3199 |   0.3928 |     0.0089 |
| bollinger |  1000.0000 |        0.2308 |         0.2095 |             0.4125 |             -0.1613 | -0.8190 |  0.5767 |         -0.7920 |  -2.3709 |   0.8296 |     0.0078 |
| momentum  |  1000.0000 |        0.2306 |         0.2093 |             0.4122 |             -0.3028 | -1.1563 |  0.7883 |         -1.1098 |  -2.9604 |   0.9865 |     0.0088 |
| all       | 10000.0000 |        0.2304 |         0.2093 |             0.4121 |             -0.3734 | -1.0776 |  0.4667 |         -1.1697 |  -2.7795 |   0.5897 |     0.0082 |

## Largest weights in the all-features model (standardised units)

| feature        |   shift |   drift |
|:---------------|--------:|--------:|
| atr_ratio_5m   | -0.0126 | -0.0118 |
| bb_width_5m    | -0.0106 | -0.0087 |
| mom15_1m       | -0.0118 | -0.0073 |
| mom3_5m        | -0.0109 | -0.0070 |
| vwap_dist_15m  | -0.0096 | -0.0078 |
| mom1_15m       | -0.0099 | -0.0060 |
| ema_spread_1m  | -0.0095 | -0.0054 |
| vwap_dist_1m   | -0.0087 | -0.0054 |
| mom5_5m        | -0.0085 | -0.0044 |
| rsi14_1m       | -0.0082 | -0.0045 |
| vwap_dist_5m   | -0.0069 | -0.0044 |
| bb_width_15m   | -0.0073 | -0.0039 |
| ema9_slope_5m  | -0.0063 | -0.0031 |
| ema21_slope_1m | -0.0061 | -0.0030 |
| mom5_15m       |  0.0048 |  0.0033 |
