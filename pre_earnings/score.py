"""Pre-earnings stock score CLI.

    python score.py NVDA
    python score.py NVDA JPM XOM
    python score.py --watchlist tickers.txt
    python score.py NVDA --as-of 2024-05-15     # historical: current-only data is skipped

Informational only - not financial advice.
"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from core.calendar import earnings_warnings, next_earnings  # noqa: E402
from core.composite import compute_composite  # noqa: E402
from core.config import load_config, resolve_path  # noqa: E402
from core.context import DataContext  # noqa: E402
from core.report import DISCLAIMER, TickerReport, print_report, report_to_row, write_csv  # noqa: E402
from factors import build_factors  # noqa: E402


def read_watchlist(path: str) -> list[str]:
    out = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        s = line.split("#", 1)[0].strip().upper()
        if s:
            out.extend(t for t in s.replace(",", " ").split() if t)
    return out


def score_ticker(ctx: DataContext, ticker: str, as_of=None) -> TickerReport:
    cfg = ctx.cfg
    results = [f.evaluate(ticker, as_of) for f in build_factors(ctx)]
    comp = compute_composite(results, cfg["weights"], cfg["thresholds"], cfg["min_factors"])
    as_of_ts = ctx.resolve_as_of(as_of)
    ne, days, warns = None, None, []
    if ctx.is_live(as_of):
        ne = next_earnings(ctx, ticker)
        days = ne.days_until(ctx.today)
        warns = earnings_warnings(ne, ctx.today, int(cfg["earnings_date"]["warn_days"]))
    else:
        warns = ["Historical --as-of run: forward outlook and live-only valuation inputs are excluded"]
    return TickerReport(ticker, as_of_ts, comp, ne, days, warns)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Score stocks 0-100 ahead of their next earnings report.")
    ap.add_argument("tickers", nargs="*", help="Ticker symbols, e.g. NVDA AAPL")
    ap.add_argument("--watchlist", "-w", help="Text file with one ticker per line")
    ap.add_argument("--config", "-c", help="Path to config.yaml")
    ap.add_argument("--as-of", help="Score as of a past date (YYYY-MM-DD) using point-in-time data only")
    ap.add_argument("--no-cache", action="store_true", help="Ignore and don't write the local cache")
    ap.add_argument("--no-csv", action="store_true", help="Don't write CSV output")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING, format="%(levelname)s %(name)s: %(message)s"
    )
    if not args.verbose:
        logging.getLogger("yfinance").setLevel(logging.CRITICAL)

    tickers = [t.upper() for t in args.tickers]
    if args.watchlist:
        tickers += read_watchlist(args.watchlist)
    tickers = list(dict.fromkeys(tickers))
    if not tickers:
        ap.error("give at least one ticker or --watchlist FILE")

    cfg = load_config(args.config)
    ctx = DataContext(cfg, use_cache=not args.no_cache)

    from rich.console import Console

    console = Console()
    run_ts = pd.Timestamp.now()
    rows, summary = [], []
    for t in tickers:
        with console.status(f"Scoring {t}..."):
            try:
                rep = score_ticker(ctx, t, args.as_of)
            except Exception as exc:  # noqa: BLE001 - one bad ticker must not stop a watchlist
                console.print(f"[red]{t}: failed ({exc})[/red]")
                continue
        print_report(rep, console)
        rows.append(report_to_row(rep, run_ts))
        summary.append(rep)

    if len(summary) > 1:
        from rich.table import Table

        st = Table(title="Watchlist summary (sorted by score)")
        for col in ("Ticker", "Score", "Rec", "Next earnings", "Days", "Factors used"):
            st.add_column(col)
        for rep in sorted(summary, key=lambda r: -(r.composite.score or -1)):
            ne = rep.next_earnings
            used = sum(1 for r in rep.composite.rows if r.score is not None)
            st.add_row(
                rep.ticker,
                "n/a" if rep.composite.score is None else f"{rep.composite.score:.1f}",
                rep.composite.recommendation,
                (ne.date.strftime("%Y-%m-%d") + ("" if ne.confirmed else "*")) if ne and ne.date is not None else "?",
                "" if rep.days_until is None else str(rep.days_until),
                f"{used}/{len(rep.composite.rows)}",
            )
        console.print(st)
        console.print("  * = unconfirmed date")
        console.print(f"  [dim italic]{DISCLAIMER}[/dim italic]")

    if rows and not args.no_csv:
        run_path, hist_path = write_csv(rows, resolve_path(cfg, cfg["output"]["results_dir"]), run_ts)
        console.print(f"Saved {run_path} (and appended to {hist_path.name})")
    return 0 if rows else 1


if __name__ == "__main__":
    raise SystemExit(main())
