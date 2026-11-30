# Trader Vic trend analyzer

A Python tool that applies the trend methods from Victor Sperandeo's
*Trader Vic: Methods of a Wall Street Master* to daily OHLCV data. Give it one
or more tickers and it tells you where each stock is in its trend, which rules
fired, and why.

```
python -m sperandeo analyze AAPL MSFT NVDA --chart --fred
```

## Setup (Windows + VS Code)

Use **Python 3.12**. Python 3.14 will not work, because numba and vectorbt
don't support it yet.

```powershell
cd trader_vic
py -3.12 -m venv .venv
.venv\Scripts\activate
python -m pip install --upgrade pip
pip install -r requirements.txt
python -m pytest            # 60 tests, ~5 s
```

In VS Code, run **Python: Select Interpreter** and pick
`trader_vic\.venv\Scripts\python.exe`. The test explorer finds `tests/`
automatically.

The pins in `requirements.txt` (numpy 2.5.5, pandas 3.1.1, numba 0.68.1,
vectorbt 1.2.2, yfinance 1.8.0, pandas-datareader 0.11.1, plotly 7.2.0,
typer 0.29.3) were installed into a fresh 3.12 venv and the full suite passed.

## Usage

```powershell
# full report: text explanation of every rule, plus SPY and Dow context
python -m sperandeo analyze AAPL MSFT

# options
python -m sperandeo analyze AAPL --lookback 5 --2b-bars 3 --level intermediate `
    --account 50000 --risk-pct 1 --chart --fred --json

# offline: your own CSV (Date,Open,High,Low,Close[,Volume]) or synthetic data
python -m sperandeo analyze XYZ --csv xyz.csv --no-market
python -m sperandeo analyze DEMO --demo

# walk-forward backtest of the 1-2-3 and 2B signals with vectorbt
python -m sperandeo backtest AAPL --ma-filter
python -m sperandeo backtest AAPL --short --step 2     # step>1 = faster, coarser
```

`--chart` writes `output/<TICKER>.html`, an interactive plotly chart with
candles, minor, intermediate and primary swings, the Sperandeo trendline, the
200-day MA, 2B markers, 1-2-3 condition labels, and the stop and target.
Downloads are cached in `.cache/` for 12 hours.

### Reading the report

```
WHERE IT IS: Primary uptrend; in a secondary correction (48% retraced, normal (1/3-2/3)); 1-2-3 bearish 2/3.
Rules that fired:
  * (3) Sperandeo trendline: intermediate uptrend line BROKEN
  * (4) 1-2-3 reversal: 2/3 (bearish reversal of the intermediate uptrend)
[FIRED] (4) 1-2-3 reversal - 2/3 ...
        [x] (1) Trendline broken on 2025-10-14: close 181.20 below the line (183.95)
        [x] (2) Failed to make a new high on the retest on 2025-10-29: rally to 192.10 stalled below the 196.40 high
        [ ] (3) Price went past the prior minor swing low: watch 176.80 (minor swing of 2025-10-21); last close 184.30
```

The headline is a one-line summary. Below it, each rule shows `FIRED` or `-`,
then a status line, then the specific prices and dates that triggered it.
(The excerpt above is illustrative.)

## Rules → modules

| # | Rule | Module | Notes |
|---|------|--------|-------|
| 1 | Swing detection | `swings.py` | Minor pivot = high/low of `lookback` bars each side (default 5). Intermediate = minor pivots that stand above/below `1` neighbouring minor pivot each side; primary = intermediate pivots vs `2` neighbours. Each swing carries `confirmed_idx` (when it was knowable). The unconfirmed tail becomes a *provisional* swing. |
| 2 | Dow trend classification | `trend.py` | HH+HL = up, LH+LL = down, mixed = trend kept but "weakening". Run on all three levels. Secondary corrections are intermediate legs against the primary trend, measured as % of the prior with-trend leg. 1/3-2/3 is flagged as normal and >100% as "trend in question". |
| 3 | Sperandeo trendline | `trendline.py` | Lowest low → highest minor low before the highest high, not cutting any bar's low in between. Downtrend mirrored. Break = close through the line. |
| 4 | 1-2-3 reversal | `reversal123.py` | Reports 0/3-3/3, with dates and whether the conditions came in order. A 2B at the extreme counts as condition 2. |
| 5 | 2B | `pattern2b.py` | Breakout past a confirmed swing, then a close back through it within N bars (default 3, breakout bar = bar 1). Flags whether it came at a trend extreme (default 63 bars). Also reports an open "watch" while the window is still running. |
| 6 | Four-day rule | `fourday.py` | 4 straight closes against the trend, starting from an intermediate extreme, after a "long" leg. "Long" defaults to the median length of the stock's own past intermediate legs. |
| 7 | Moving averages | `moving_avg.py` | 200-day and 10-week (W-FRI bars). Verdict is confirms / contradicts / neutral, used only as confirmation. |
| 8 | Trend-age statistics | `trend_stats.py` | Up and down leg distributions (bars and %) per level, from the stock and from SPY. The current leg gets an age percentile, a size percentile, the odds it runs longer, and the median extra run of past legs that reached this age. Fewer than 5 past legs is labelled "insufficient history". |
| 9 | Market context | `market.py` | SPY runs through the same analyzer. ^DJI vs ^DJT non-confirmation at intermediate swings. Optional FRED Fed funds and M2 panel. |
| 10 | Risk / reward | `risk.py` | Stop beyond the invalidating swing plus 0.25 ATR. Target = next intermediate swing, then primary, then minor, then the median leg size from rule 8. Flags R:R under 3:1. Shares = account × risk% ÷ (entry − stop), capped at the account size. |

`analyzer.py` runs all of them and builds the explanations. `report.py`
renders text and JSON, `charts.py` builds the plotly chart, `backtest.py`
runs the vectorbt backtest, and `cli.py` is the typer CLI.

## Interpretation choices (worth knowing)

These are places where the book leaves room for judgment. Each one is
configurable or isolated in one function.

- **Trend levels come from swings of swings, not % filters.** This keeps
  every level anchored on real minor pivots. If the levels look too fine or
  too coarse for a given stock, adjust `Config.intermediate_window` and
  `Config.primary_window`.
- **Trendline guard:** a candidate minor low is rejected if price *closed*
  through the resulting line before the highest high. Otherwise the line
  would already be "broken" before the trend peaked. If no minor low
  qualifies, the shallowest valid tangent is used and the report says so.
- **The trendline is anchored at the start of the current trend at the chosen
  level.** An old intermediate trend therefore gives a shallow line. Use
  `--level minor` for an earlier, more sensitive 1-2-3.
- **1-2-3 condition 3 uses closes** (`use_close=True`), consistent with
  "close through the line" for condition 1.
- **No look-ahead in the backtest.** 2B events use only swings confirmed
  before the breakout. The 1-2-3 is re-evaluated on `df.iloc[:t+1]` each bar.
  This costs about 6 s per 1,000 bars; `--step` trades accuracy for speed.

## Status

- All 60 unit and integration tests pass on the pinned stack. Each rule
  module has its own test file in `tests/`, built on hand-constructed price
  paths whose correct answer is known.
- I could not reach Yahoo or FRED from the sandbox where this was built, so
  the live download paths (`fetch_ohlcv`, `fetch_fred`) are untested against
  real responses. Everything downstream of the DataFrame is tested. The
  yfinance MultiIndex-column format is handled and tested. If
  pandas-datareader fails on FRED, `fetch_fred` falls back to FRED's public
  CSV endpoint.
- This is an analysis aid, not trading advice.
