# Technical features vs baseline: ETH

Baseline: `close/hl480/empirical`. Train/test cut 2026-11-20 17:15:00+00:00; 1151 test windows.

Chosen on inner validation: **vwap**. Versus recalibration-only on test: -0.56e-3 (95% CI -1.36 to +0.32).

**Adopted: NO**. Adoption needs the chosen model to beat both the baseline and recalibration-only on test log loss, with a 95% interval below zero.

Negative Δ = better than baseline. Intervals are a block bootstrap over 15-minute windows.

| model     |    lambda |   val_logloss |   test_logloss |   test_atm_logloss |   Δ vs base (×1e-3) |      lo |     hi |   Δ ATM (×1e-3) |   ATM lo |   ATM hi |   test_ece |
|:----------|----------:|--------------:|---------------:|-------------------:|--------------------:|--------:|-------:|----------------:|---------:|---------:|-----------:|
| recal     |    0.0000 |        0.2314 |         0.1980 |             0.4180 |              0.0708 | -0.0969 | 0.2499 |          0.2382 |  -0.2806 |   0.7297 |     0.0085 |
| vwap      |    1.0000 |        0.2303 |         0.1975 |             0.4173 |             -0.4872 | -1.3210 | 0.4100 |         -0.5105 |  -2.7078 |   1.6390 |     0.0094 |
| ema       |    1.0000 |        0.2304 |         0.1972 |             0.4166 |             -0.7818 | -1.7160 | 0.2226 |         -1.2033 |  -3.5914 |   1.1539 |     0.0089 |
| rsi       | 1000.0000 |        0.2306 |         0.1973 |             0.4163 |             -0.6071 | -1.3455 | 0.1614 |         -1.4649 |  -3.2454 |   0.3609 |     0.0094 |
| atr       |   10.0000 |        0.2311 |         0.1982 |             0.4192 |              0.2486 | -0.3521 | 0.7951 |          1.4495 |  -0.2259 |   3.0562 |     0.0091 |
| bollinger | 1000.0000 |        0.2308 |         0.1974 |             0.4172 |             -0.5818 | -1.3188 | 0.1029 |         -0.5998 |  -2.4924 |   1.2271 |     0.0090 |
| momentum  | 1000.0000 |        0.2305 |         0.1973 |             0.4165 |             -0.6287 | -1.4229 | 0.2285 |         -1.3106 |  -3.2156 |   0.5967 |     0.0090 |
| all       | 1000.0000 |        0.2303 |         0.1973 |             0.4175 |             -0.6112 | -1.6182 | 0.5192 |         -0.2520 |  -2.9766 |   2.4208 |     0.0086 |

## Largest weights in the all-features model (standardised units)

| feature        |   shift |   drift |
|:---------------|--------:|--------:|
| vwap_dist_5m   | -0.0480 | -0.0312 |
| atr_ratio_5m   | -0.0323 | -0.0417 |
| ema9_slope_15m |  0.0296 |  0.0340 |
| mom5_5m        | -0.0328 | -0.0220 |
| bb_pctb_15m    |  0.0283 |  0.0177 |
| ema_spread_15m | -0.0307 | -0.0130 |
| bb_width_15m   |  0.0259 |  0.0149 |
| rsi14_15m      | -0.0288 | -0.0113 |
| mom15_5m       | -0.0275 | -0.0111 |
| rsi14_1m       | -0.0193 | -0.0191 |
| atr_ratio_1m   | -0.0138 | -0.0228 |
| mom5_1m        |  0.0187 |  0.0159 |
| ema_spread_1m  | -0.0182 | -0.0136 |
| atr_ratio_15m  |  0.0206 |  0.0062 |
| bb_width_1m    | -0.0100 |  0.0135 |
