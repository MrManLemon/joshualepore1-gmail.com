# Technical features vs baseline: GOLD

Baseline: `close/hl240/t`. Train/test cut 2026-11-19 09:15:00+00:00; 683 test windows.

Chosen on inner validation: **atr**. Versus recalibration-only on test: +0.66e-3 (95% CI -0.39 to +1.76).

**Adopted: NO**. Adoption needs the chosen model to beat both the baseline and recalibration-only on test log loss, with a 95% interval below zero.

Negative Δ = better than baseline. Intervals are a block bootstrap over 15-minute windows.

| model     |      lambda |   val_logloss |   test_logloss |   test_atm_logloss |   Δ vs base (×1e-3) |      lo |     hi |   Δ ATM (×1e-3) |   ATM lo |   ATM hi |   test_ece |
|:----------|------------:|--------------:|---------------:|-------------------:|--------------------:|--------:|-------:|----------------:|---------:|---------:|-----------:|
| recal     |      0.0000 |        0.2287 |         0.2349 |             0.3946 |              0.3490 | -0.0602 | 0.7906 |          0.0252 |  -0.5933 |   0.6168 |     0.0088 |
| vwap      |  10000.0000 |        0.2286 |         0.2347 |             0.3940 |              0.1945 | -0.3411 | 0.7525 |         -0.6043 |  -1.3109 |   0.0869 |     0.0080 |
| ema       |  10000.0000 |        0.2287 |         0.2346 |             0.3938 |              0.0840 | -0.5366 | 0.7148 |         -0.8492 |  -1.5962 |  -0.0490 |     0.0078 |
| rsi       |     10.0000 |        0.2284 |         0.2348 |             0.3937 |              0.2474 | -0.9009 | 1.3865 |         -0.9446 |  -2.7282 |   1.0866 |     0.0076 |
| atr       |    100.0000 |        0.2282 |         0.2355 |             0.3965 |              1.0108 | -0.1374 | 2.1206 |          1.9165 |  -0.7089 |   4.5693 |     0.0104 |
| bollinger |  10000.0000 |        0.2286 |         0.2348 |             0.3942 |              0.2603 | -0.3002 | 0.8119 |         -0.3730 |  -1.0840 |   0.3570 |     0.0079 |
| momentum  | 100000.0000 |        0.2287 |         0.2348 |             0.3944 |              0.2736 | -0.1666 | 0.7378 |         -0.2187 |  -0.7944 |   0.3531 |     0.0084 |
| all       | 100000.0000 |        0.2287 |         0.2347 |             0.3941 |              0.1940 | -0.3192 | 0.7109 |         -0.4922 |  -1.1039 |   0.1546 |     0.0081 |

## Largest weights in the all-features model (standardised units)

| feature        |   shift |   drift |
|:---------------|--------:|--------:|
| atr_ratio_5m   | -0.0012 | -0.0012 |
| atr_ratio_15m  | -0.0011 | -0.0011 |
| bb_pctb_1m     | -0.0012 | -0.0008 |
| ema9_slope_1m  | -0.0012 | -0.0008 |
| mom5_1m        | -0.0011 | -0.0008 |
| vwap_dist_5m   | -0.0012 | -0.0007 |
| bb_pctb_5m     | -0.0012 | -0.0007 |
| mom1_5m        | -0.0010 | -0.0008 |
| mom3_1m        | -0.0011 | -0.0008 |
| vwap_dist_1m   | -0.0011 | -0.0007 |
| mom1_1m        | -0.0010 | -0.0008 |
| rsi14_1m       | -0.0011 | -0.0006 |
| ema21_slope_1m | -0.0011 | -0.0006 |
| mom15_1m       | -0.0010 | -0.0005 |
| rsi14_5m       | -0.0010 | -0.0005 |
