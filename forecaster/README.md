# Short-horizon prediction-market forecaster

Calibrated `P(asset settles >= strike)` for Robinhood's 15-minute
"Will [ASSET] be above $[STRIKE] at [TIME]?" contracts (BTC, ETH, XRP, Gold,
WTI), plus a YES / NO / NO TRADE call after fees.

**Status:** data layer, baseline model, calibration backtest, CLI, a phone
calculator (`mobile/index.html`) and the section 3 technical-feature test are
built. **No technical feature set beat the baseline out of sample**, so the
tool currently decides on the baseline alone (see "Technical features" below).

```bash
pip install -r requirements.txt
python -m forecaster fetch    --asset BTC --days 30     # cache 1m bars to data_cache/*.parquet
python -m forecaster backtest --asset BTC --offline     # writes reports/baseline_BTC.{md,json}
python -m forecaster features --asset BTC --offline     # writes reports/features_BTC.{md,json}
python -m forecaster mismatch --asset BTC               # Coinbase vs Kraken gap vs 15-min move size
python -m forecaster predict  --asset BTC --strike 59809.45 --expiry 12:45 --yes-price 54
python -m forecaster predict  --asset GOLD --strike 3670 --expiry 12:45 --yes-price 50 --ref-price 3668.5
python -m pytest -q tests
```

`--expiry HH:MM` means today in US/Eastern, which is the time zone Robinhood
shows. Other flags: `--no-price` (the real NO ask; the default is 100 − YES),
`--fee-model flat|kalshi|none`, `--min-edge` (cents, default 3), `--dist` to
override the tail model, `--now` to replay a past moment, and `--json`.

## 1. Settlement source: what I could and couldn't verify

I couldn't fetch robinhood.com or kalshi.com from this environment, so
everything below comes from search results and third-party summaries.
**Open the contract's Rules in the Robinhood app and confirm before trading.**

| Asset | Settlement source | Proxy used | How big the mismatch could be |
|---|---|---|---|
| BTC / ETH / XRP | Robinhood routes these contracts to **Kalshi**. Kalshi's 15-min crypto markets reportedly settle on the **CF Benchmarks Real-Time Index** (BRTI for BTC), using the **simple average of the 60 one-second prints before the close**. The window's "target" appears to be the same 60s average just before the window opens. | Coinbase Exchange 1m candles + live ticker (Coinbase is an index constituent). | Measured Coinbase−Kraken 1m close gap: **BTC mean ≈0.9 bp, p95 ≈2.4 bp; XRP mean ≈1.6 bp, p95 ≈4.5 bp**. That's 0.03–0.06 of a 15-min standard deviation. The composite index should sit closer to Coinbase than another single venue does, so for crypto **the proxy error is small**. It only matters when the price sits within a few bps of the strike near expiry. |
| Gold | **Unknown.** It could be the CME GC front month or a spot XAU reference. | Yahoo `GC=F` (continuous front month). | **Potentially large.** Spot vs front-month basis is often tens of dollars, versus a 15-min standard deviation of only ~$5–6. Yahoo's CME data is also **delayed ~10 min**. |
| WTI | **Unknown.** It's probably the CME CL front month, but which month and which print is unverified. | Yahoo `CL=F`. | Same issue: roll-month ambiguity, plus the 10-minute delay. |

**How the tool handles this:**
- **Settlement averaging.** The model accounts for the 60s average (see `baseline.py`). That removes 40 seconds' worth of variance, which matters in the last few minutes.
- **Gold and oil.** `predict` returns **NO TRADE** unless you pass `--ref-price`, the live settlement price Robinhood displays. Only volatility, a relative quantity, comes from Yahoo. `--allow-proxy` overrides this.
- **Market hours.** CME hours are enforced: Sunday 18:00 ET to Friday 17:00 ET, with a daily 17:00–18:00 ET halt. A contract that is open now or expiring during a halt or weekend gets NO TRADE. Exchange holidays are not modelled.
- **Gaps.** Returns across gaps aren't used for volatility, and backtest windows that contain a missing minute are dropped.

Fees are configurable in `config.py` and are **unverified**. The default
`flat` model is a $0.01 Robinhood commission plus a $0.01 exchange fee.
`--fee-model kalshi` instead uses Kalshi's `ceil(0.07·P·(1−P))` taker fee.
Check a real fill confirmation and set these to match.

## 2. Data

- **Crypto:** Coinbase public candles (Kraken is used only for the mismatch check, because Kraken serves just the last 720 bars).
- **Gold / WTI:** yfinance. Yahoo keeps 1m bars for about 30 days (fetched in 7-day chunks) and 5m/15m bars for about 60 days. Every refresh *appends* to the parquet cache, so history builds up beyond Yahoo's window if you run `fetch` regularly.
- **Cache:** `data_cache/` is git-ignored. The backtest reports record the exact data range they used.

## 3. Baseline model

`P = 1 − F((ln K − μ) / sd)`, where:
- μ and sd are the zero-drift lognormal moments of the **60s-averaged** settlement.
- Volatility comes from an EWMA of per-minute variance: close-to-close, Parkinson or Garman-Klass.
- F is a standard normal, a scaled normal, a fitted Student-t, or the empirical distribution of standardized shocks from the training period.

### Backtest (`reports/baseline_*.md`)

There's no free history of contract prices, so this measures **calibration**,
not P&L. The setup:
- Synthetic contracts on every 15-minute window over about 30 days.
- ATM strike = the 60s average before the window opens.
- Four more strikes at ±0.75 and ±1.5 times the 15-min standard deviation.
- Predictions at 15, 10, 5, 3 and 1 minutes left.
- A 60/40 chronological train/test split, with the configuration selected on train log loss over 72 combinations.

Test-set results (lower is better):

| Asset | Selected | all-strike log loss | vs `close/hl30/normal` | vs `gk/hl30/normal` | ECE sel. | ECE ref | ATM log loss sel. | ATM ref | GK z-std | close z-std |
|---|---|---|---|---|---|---|---|---|---|---|
| BTC | `close/hl480/empirical` | 0.2087 | 0.2295 | 0.2532 | 0.007 | 0.017 | 0.4219 | 0.4191 | 1.21 | 1.00 |
| ETH | `close/hl480/empirical` | 0.1980 | 0.2208 | 0.2315 | 0.008 | 0.023 | 0.4178 | 0.4127 | 1.17 | 1.04 |
| XRP | `close/hl480/empirical` | 0.2096 | 0.2282 | 0.2474 | 0.009 | 0.019 | 0.4133 | 0.4104 | 1.08 | 0.95 |
| GOLD | `close/hl240/t` | 0.2345 | 0.2543 | 0.2715 | 0.006 | 0.009 | 0.3946 | 0.3947 | 1.04 | 0.96 |
| WTI | `close/hl480/empirical` | 0.2363 | 0.2472 | 0.2644 | 0.008 | 0.012 | 0.3987 | 0.3960 | 1.09 | 0.98 |

What the backtest shows:
1. **Close-to-close volatility beats Garman-Klass and Parkinson.** Range estimators built from 1m bars understate realized 15-min variance by about 10–20% (z-std 1.08–1.21). A fitted scale fixes this partly but not completely.
2. **Long half-lives (4–8 hours of 1m bars) and fat tails** (empirical, or t with ν≈4) improve all-strike log loss by 5–10% and cut calibration error roughly in half. Most of the gain is in the tails: plain Gaussian models misprice the ±1.5σ strikes.
3. **At the money, everything ties.** Differences are about 0.003, which is noise. Selecting on ATM alone just picked noise. The selected models stay well calibrated at the money: every probability bin is within about 2 standard errors of the realized frequency.
4. **Sample size is limited.** Rows within a window are correlated, so the effective sample is ~1,100 test windows per crypto asset and ~650 for futures. Re-run after more data accumulates.

This selected configuration is **the benchmark that every later feature must beat**.

## Technical features (section 3)

`features.py` computes these on 1m, 5m and 15m bars:
- VWAP distance (rolling 20 bars)
- EMA 9 and 21 slopes, and the 9−21 spread
- RSI(14)
- ATR(14) relative to close-to-close volatility
- Bollinger %B and bandwidth
- Momentum over 1, 3, 5 and 15 bars

Each value is divided by recent volatility so it means the same thing in calm and wild markets. A feature is only usable once its bar has closed, and a test checks that there is no lookahead.

`residual.py` fits an L2-penalised logistic regression on top of the baseline's
probability, with each feature entering as a one-off shift and as a drift that
continues to expiry. The protocol:
- **Train/test split:** the same as the baseline backtest.
- **Feature set and penalty:** chosen on the last quarter of the training period. The test period is scored once.
- **Error bars:** from resampling whole 15-minute windows.
- **Adoption rule:** a feature model is used only if it beats both the baseline and a recalibration-only control, with a 95% interval below zero.

Results (test log loss change versus the baseline, ×10⁻³; negative is better):

| Asset | Chosen on validation | Change [95% CI] | At-the-money change | Adopted |
|---|---|---|---|---|
| BTC | rsi | −0.53 [−1.06, +0.02] | −0.90 [−2.07, +0.32] | no |
| ETH | vwap | −0.49 [−1.32, +0.41] | −0.51 [−2.71, +1.64] | no |
| XRP | all | −0.37 [−1.08, +0.47] | −1.17 [−2.78, +0.59] | no |
| GOLD | atr | +1.01 [−0.14, +2.12] | +1.92 [−0.71, +4.57] | no |
| WTI | bollinger | +0.39 [−0.59, +1.42] | +2.33 [−0.35, +4.93] | no |

What this shows:
- **Crypto: small and not significant.** Every feature group nudges log loss down by about 0.5×10⁻³ against a baseline of about 0.21. That's roughly 0.25%, much less than the fee on a contract. A few groups (VWAP, EMA, momentum on BTC) clear zero on their own. Choosing one of them after seeing the test results would be cherry-picking, and the group chosen in advance does not clear zero.
- **The weights point to short-term mean reversion.** Price above its VWAP, or recent positive momentum, slightly lowers P(up). That is consistent with last-trade bounce against a 60-second settlement average. A cleaner next test is to feed the baseline a smoothed current price (for example, the average of the last minute) instead of adding indicators.
- **Gold and oil: features make forecasts worse.**
- **What would change the verdict:** more data. Re-run `fetch` then `features` regularly. `predict` uses a feature model automatically once a rerun adopts one.

## Next
- **Smoothed current price** (see above).
- **Intraday volatility seasonality** (US open, CME session times). This is the most likely next improvement to the baseline itself.
- **Real contract prices.** Log Robinhood YES/NO quotes over time; that's the only way to backtest actual edge and P&L, as opposed to calibration.
