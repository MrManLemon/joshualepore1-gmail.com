# Pre-Earnings Stock Score

Scores a stock 0–100 before its next earnings report and gives a BUY / HOLD / AVOID recommendation, based on 9 factors. It also includes a strict point-in-time backtest.

> **Informational and educational only. Not financial advice.** Free data sources are unofficial and can be wrong, stale or missing.

## Setup (Windows + VS Code, Python 3.12)

```powershell
cd pre_earnings
py -3.12 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env      # then fill in your keys
pytest                      # 82 tests, no network needed
```

| Key in `.env` | Used for | Without it |
|---|---|---|
| `ALPACA_API_KEY`, `ALPACA_SECRET_KEY` | News headlines (Benzinga feed, history back to 2015) | Falls back to Finnhub, otherwise the news factor is dropped |
| `FINNHUB_API_KEY` | News fallback, peer list, earnings-date cross-check | Peers come from the Yahoo industry list; the earnings date isn't cross-checked |
| `ALPHAVANTAGE_API_KEY` | ~20 years of quarterly EPS with before/after-market timing (better backtest) | yfinance history only (`earnings_dates_limit`, about 15 years at best) |

Keys are read from `.env` and are never hard-coded. `.env`, `.cache/` and `results/` are git-ignored.

## Usage

```powershell
python score.py NVDA
python score.py NVDA JPM XOM
python score.py --watchlist tickers.txt
python score.py NVDA --as-of 2024-05-15   # historical run with point-in-time data only
python backtest.py                         # 25 tickers in backtest_tickers.txt
python backtest.py AAPL JPM XOM --start 2018-01-01 --days-before 5
```

### Interactive dashboard

```powershell
python make_dashboard.py                 # tickers.txt + backtest_tickers.txt
python make_dashboard.py NVDA AMD JPM    # or any tickers
```

Writes `results/dashboard.html`; open it in any browser. It includes each stock's factor breakdown, next earnings date and 6-month price line, plus the latest backtest verdict. Weight sliders, thresholds and RSI mode recalculate the scores instantly on the page.

### What `score.py` outputs

- A table with each factor's sub-score, effective weight, contribution and a one-line explanation.
- The composite score and the recommendation.
- Days until the next earnings report, with warnings if:
  - the report is fewer than 3 days away;
  - the date is unconfirmed: Yahoo marks it as an estimate, only a date range is published, or the sources disagree.
- `results/scores_YYYYMMDD_HHMMSS.csv` for each run.
- `results/score_history.csv`, which every run appends to, so you can track scores over time.

### Scoring

- Each factor returns a sub-score from 0 to 100, where 50 is neutral.
- The composite is the weighted average. Weights are set in `config.yaml` (relative; default 1.0 each = equal weight, 1/9 each).
- If a factor has no data, it is **dropped and the remaining weights are re-normalized**. The output flags which factors were dropped.
- If fewer than `min_factors` (default 4) have data, the result is `INSUFFICIENT DATA`.
- Default thresholds: ≥65 BUY, 45–64.99 HOLD, <45 AVOID (configurable).

## Factors (`factors/`)

Every factor has the same interface: `get_data(ticker, as_of_date)` and `score(data) -> (0–100 or None, explanation)`.

| # | Factor | Source | What it measures | Backtest |
|---|---|---|---|---|
| 1 | `earnings_history` | yfinance earnings table (+ Alpha Vantage) | Beat rate and average EPS surprise over the last 8 quarters; average post-report move | ✅ full |
| 2 | `stock_trend` | yfinance prices | Distance from the 20/50/200-day SMA, 50-day SMA slope, 1M and 3M returns | ✅ full |
| 3 | `market_trend` | SPY, sector SPDR ETF, ^VIX | Both ETFs vs their 50/200-day SMA; VIX level | ✅ full |
| 4 | `news_sentiment` | Alpaca News → Finnhub | VADER plus a finance word list; 14 days of headlines, half-life 3 days, pulled toward 50 when there are few headlines | ✅ full (timestamped) |
| 5 | `valuation` | Price + reported EPS; Yahoo quote | Price / trailing-4-quarter EPS vs its 5-year median; forward P/E; P/E vs peers; position in the 52-week range | ⚠️ partial: forward P/E and peer P/E are live-only |
| 6 | `rsi` | Prices | 14-day Wilder RSI. Contrarian by default (<30 bullish, >70 bearish); `mode: momentum` inverts it | ✅ full |
| 7 | `peer_earnings` | Peers: config override → Finnhub → Yahoo industry | Surprise %, beat rate and post-report move of peers that reported in the last 75 days | ✅ (uses today's peer list) |
| 8 | `forward_outlook` | yfinance estimates | Expected EPS and revenue growth for the current quarter and year, 30-day up/down revisions, 30- and 90-day consensus drift, guidance keywords in headlines | ❌ current-only, excluded |
| 9 | `options_flow` | yfinance option chains | Put/call volume and open-interest ratios, ~10% OTM put-vs-call IV skew, unusual strikes (volume ≥ 1.5× open interest). Also shows the earnings move options price (isolated from the IV term structure around the report; plain straddle when the report is within 2 weeks; shown only within 30 days of the report) vs the average past post-report move | ❌ snapshot-only, excluded |

Scoring choices worth knowing:

- **Options flow is a positioning read, not trade-level flow.** Free option chains give each contract's volume, open interest and implied volatility, but not sweeps, blocks or whether a trade was a buy or a sell, so heavy call volume can be call selling. Stocks whose options traded fewer than 500 contracts drop the factor.

- **Earnings timing.**
  - A report before the open or during market hours makes the report date the reaction day.
  - A report after the close makes the next session the reaction day.
  - If the timing is unknown, a 2-session window is used.
- **Negative EPS.** P/E is not meaningful, so valuation uses `negative_eps_score` (default 40) for that part and skips the forward-P/E-vs-history comparison.
- **No news vs unavailable news.**
  - If the news source answered with zero headlines, the score is a neutral 50.
  - If no source is configured or the API failed, the factor is dropped.
- **Guidance** is a regular-expression heuristic on headlines ("raises guidance", "cuts outlook"…) with a 10% weight inside factor 8. There is no free structured guidance data.
- **FinBERT.** Set `news_sentiment.model: finbert` in the config and `pip install transformers torch` (large download). If that isn't installed, it falls back to VADER.

## Backtest (`backtest.py`)

**Event setup:**

- **Entry:** the close `days_before` (default 5) trading days before the report session.
- **Scores:** every point-in-time factor is computed with `as_of = entry date`.
- **Returns:** entry close → close of the first post-report session ("1d"), and → the 5th post-report close ("5d"). Both raw and in excess of SPY.

**Point-in-time rules.** All data goes through `core/context.py`, which only returns information known at the scoring date:

- prices up to and including the entry close;
- earnings whose reaction session had already closed;
- news published before 16:00 New York time on the entry date.

`tests/test_no_lookahead.py` scrambles all *future* prices, EPS figures and headlines, and checks that the historical scores don't change.

**Walk-forward:**

- Expanding window with yearly test folds.
- Training only uses events whose exit date falls before the test year starts.
- Per-factor rank correlations (ICs) are learned on the training data. Equal weights, IC-learned weights and each factor alone are then compared on the unseen year.

**Report** (`results/backtest_*.md`, events in `backtest_events_*.csv`):

- hit rate for BUY and AVOID vs the base rate;
- mean and median return per bucket and per quintile, with bootstrap 95% confidence intervals;
- each factor's IC, t-stat, hit rate and top-vs-bottom-third return spread;
- the learned weights for each fold.

Point-in-time scores are cached in `results/backtest_events_*.pkl`; use `--rescore` to rebuild them.

**Known limitations** (also printed in every report):

- survivorship bias in the ticker list;
- today's peer list and sector are applied to the past;
- EPS estimates are the final consensus, not a timestamped snapshot;
- vendor timing labels can be wrong;
- no trading costs;
- events that share dates are correlated, so the effective sample is smaller than the event count.

The backtest validates 7 factors (one of them partial), **not** the full live 9-factor score.

## Layout

```
score.py, backtest.py, config.yaml, .env.example
core/       config, cache, context (point-in-time gateway), events, calendar,
            sentiment, indicators, normalize, composite, evaluation, report
core/clients/   yfinance, Alpaca news, Finnhub, Alpha Vantage (cached, retried; return None on failure)
factors/    one module per factor + base.py (interface, point-in-time flags)
tests/      one test file per factor + composite, events/calendar, evaluation, no-lookahead
```

## Rate limits and caching

Responses are cached under `.cache/`. Cache lifetimes are set under `data.ttl_hours` in the config; historical news windows never expire. Use `--no-cache` to bypass the cache.

- **yfinance** is unofficial: it gets rate-limited and changes format now and then. Calls are retried with backoff, and a failure drops the affected factor instead of crashing.
- **Alpha Vantage** allows 25 calls a day on the free tier. When the limit is hit, the run continues with yfinance data. It is only used for your own tickers, not their peers (`use_alphavantage_for_peers: false`).
