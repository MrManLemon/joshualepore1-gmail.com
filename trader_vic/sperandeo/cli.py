"""Command-line interface.

    python -m sperandeo analyze AAPL MSFT --chart
    python -m sperandeo analyze AAPL --fred --json
    python -m sperandeo backtest AAPL --ma-filter
    python -m sperandeo analyze DEMO --demo          (offline, synthetic data)
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

import typer

from .analyzer import Config, analyze
from .data import fetch_fred, fetch_ohlcv, load_csv, synthetic_ohlcv
from .market import dow_confirmation, monetary_backdrop
from .report import MarketContext, render_json, render_text, to_dict
from .swings import build_swing_set

app = typer.Typer(add_completion=False, help="Trend analysis using Victor Sperandeo's 'Trader Vic' methods.")


def _load(ticker: str, start: str, csv: Optional[Path], demo: bool, cache: Optional[Path], seed: int = 7):
    if demo:
        return synthetic_ohlcv(seed=seed + sum(map(ord, ticker)) % 1000)
    if csv is not None:
        return load_csv(csv)
    return fetch_ohlcv(ticker, start=start, cache_dir=cache)


@app.command("analyze")
def analyze_cmd(
    tickers: list[str] = typer.Argument(..., help="One or more tickers, e.g. AAPL MSFT"),
    start: str = typer.Option("2005-01-01", help="History start date"),
    lookback: int = typer.Option(5, help="Bars on each side of a minor swing pivot"),
    two_b_bars: int = typer.Option(3, "--2b-bars", help="Bars allowed for the close back through the swing"),
    level: str = typer.Option("intermediate", help="Trend level for trendline / 1-2-3: minor|intermediate|primary"),
    four_day_min_bars: Optional[int] = typer.Option(None, help="Min intermediate leg length for the four-day rule "
                                                               "(default: median of the stock's own history)"),
    recent: int = typer.Option(15, help="Bars back that an event still counts as recent"),
    account: float = typer.Option(100_000.0, help="Account size for position sizing"),
    risk_pct: float = typer.Option(1.0, help="Max %% of account risked per trade"),
    side: Optional[str] = typer.Option(None, help="Force the trade plan side: long|short"),
    market: bool = typer.Option(True, help="Run SPY + Dow Industrials/Transports context"),
    fred: bool = typer.Option(False, help="Add the FRED Fed funds / M2 monetary panel"),
    chart: bool = typer.Option(False, help="Write an interactive plotly chart per ticker"),
    out_dir: Path = typer.Option(Path("output"), help="Where charts / JSON go"),
    as_json: bool = typer.Option(False, "--json", help="Print JSON instead of text"),
    csv: Optional[Path] = typer.Option(None, help="Load OHLCV from a CSV instead of Yahoo (single ticker)"),
    demo: bool = typer.Option(False, help="Use synthetic data (no network)"),
    cache: Optional[Path] = typer.Option(Path(".cache"), help="Download cache dir (12h); pass '' to disable"),
):
    cfg = Config(lookback=lookback, two_b_bars=two_b_bars, level=level, four_day_min_bars=four_day_min_bars,
                 recent_bars=recent, account=account, risk_pct=risk_pct / 100.0, side=side)
    cache = cache if cache and str(cache) else None

    ctx = MarketContext()
    bench = None
    if market:
        try:
            spy_df = _load("SPY", start, None, demo, cache)
            spy = analyze("SPY", spy_df, cfg)
            ctx.spy = spy
            bench = ("SPY", build_swing_set(spy_df, lookback, cfg.intermediate_window, cfg.primary_window))
        except Exception as e:  # noqa: BLE001 - context is optional
            ctx.errors.append(f"SPY: {e}")
        try:
            ctx.dow = dow_confirmation(_load("^DJI", start, None, demo, cache, 1),
                                       _load("^DJT", start, None, demo, cache, 2), lookback)
        except Exception as e:  # noqa: BLE001
            ctx.errors.append(f"Dow averages: {e}")
    if fred:
        try:
            ctx.money = monetary_backdrop(fetch_fred(["FEDFUNDS", "M2SL"], start="2015-01-01"))
        except Exception as e:  # noqa: BLE001
            ctx.errors.append(f"FRED: {e}")

    results = []
    for tk in tickers:
        try:
            df = _load(tk, start, csv, demo, cache)
            a = analyze(tk.upper(), df, cfg, None if tk.upper() == "SPY" else bench)
        except Exception as e:  # noqa: BLE001
            typer.secho(f"{tk}: {e}", fg=typer.colors.RED, err=True)
            continue
        if as_json:
            results.append(to_dict(a, ctx if market or fred else None))
        else:
            typer.echo(render_text(a, ctx if market or fred else None))
            typer.echo("")
        if chart:
            from .charts import save_chart

            p = save_chart(a, out_dir / f"{tk.upper().replace('^', '_')}.html")
            typer.secho(f"chart: {p}", fg=typer.colors.GREEN, err=True)
    if as_json:
        typer.echo(json.dumps(results, indent=2, default=str))


@app.command("backtest")
def backtest_cmd(
    ticker: str,
    start: str = typer.Option("2005-01-01"),
    lookback: int = typer.Option(5),
    level: str = typer.Option("intermediate"),
    two_b_bars: int = typer.Option(3, "--2b-bars"),
    step: int = typer.Option(1, help="Re-evaluate the 1-2-3 every N bars (bigger = faster, coarser)"),
    ma_filter: bool = typer.Option(False, help="Require the 200-day MA to confirm entries"),
    short: bool = typer.Option(False, help="Also take the bearish signals short"),
    no_2b: bool = typer.Option(False, help="Disable 2B entries"),
    no_123: bool = typer.Option(False, help="Disable 1-2-3 entries"),
    csv: Optional[Path] = typer.Option(None),
    demo: bool = typer.Option(False),
    cache: Optional[Path] = typer.Option(Path(".cache")),
):
    from .backtest import generate_signals, run_backtest, summarize

    df = _load(ticker, start, csv, demo, cache if cache and str(cache) else None)
    sig = generate_signals(df, lookback, level, two_b_bars, step=step, use_2b=not no_2b, use_123=not no_123)
    pf = run_backtest(df, sig, ma_filter=ma_filter, allow_short=short)
    s = summarize(pf, df["Close"])
    typer.echo(f"{ticker.upper()} {df.index[0]:%Y-%m-%d} -> {df.index[-1]:%Y-%m-%d}")
    for k, v in s.items():
        typer.echo(f"  {k:>14}: {v:.2%}" if k not in ("trades", "sharpe", "profit_factor") else f"  {k:>14}: {v:.2f}" if k != "trades" else f"  {k:>14}: {v}")
    fired = sig.reasons[sig.reasons != ""]
    typer.echo(f"  signals: {len(fired)} (last 10 below)")
    for d, r in fired.tail(10).items():
        typer.echo(f"    {d:%Y-%m-%d}  {r}")


def main() -> None:  # pragma: no cover
    app()


if __name__ == "__main__":  # pragma: no cover
    main()
