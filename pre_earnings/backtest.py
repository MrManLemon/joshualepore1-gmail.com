"""Point-in-time backtest of the pre-earnings score.

For every past earnings report of every ticker:
  * entry  = close N trading days before the report session (config backtest.days_before)
  * score  = every point-in-time-capable factor, computed with as_of = entry date
  * return = entry close -> close of day0 (first session reflecting the report)   ["1d"]
             entry close -> close of day0 + 4 sessions                             ["5d"]
    both raw and in excess of SPY over the same dates.

Then: walk-forward (expanding window, yearly folds) comparing equal weights, IC-learned
weights and each factor on its own, out of sample.

    python backtest.py                       # tickers from config backtest.tickers_file
    python backtest.py AAPL JPM XOM --start 2018-01-01
    python backtest.py --rescore             # ignore cached event scores

Informational only - not financial advice. Past performance does not predict the future.
"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

from core.config import load_config, resolve_path  # noqa: E402
from core.context import DataContext  # noqa: E402
from core.evaluation import (  # noqa: E402
    bucket_stats,
    recommendation_hit_rate,
    signal_summary,
    walk_forward,
    weighted_composite,
)
from core.events import locate_sessions  # noqa: E402
from core.report import DISCLAIMER  # noqa: E402
from factors import PIT, FACTOR_CLASSES, build_factors  # noqa: E402
from score import read_watchlist  # noqa: E402

log = logging.getLogger("backtest")

HORIZONS = {"1d": 0, "5d": 4}  # sessions after day0


def build_event_table(ctx: DataContext, tickers: list[str], start: pd.Timestamp, days_before: int) -> pd.DataFrame:
    """One row per past report with entry/exit dates and realized returns (no scores yet)."""
    if days_before < 1:
        raise ValueError("days_before must be >= 1 (entry must precede the report)")
    bench_sym = ctx.cfg["backtest"]["benchmark"]
    bench = ctx.prices(bench_sym)
    rows = []
    for t in tickers:
        px = ctx.prices(t)
        if px is None:
            log.warning("%s: no prices, skipped", t)
            continue
        ev = ctx.earnings_events(t)  # all reported events known as of today
        ev = ev[ev["report_date"] >= start]
        idx = px.index
        adj = px["Adj Close"]
        for r in ev.itertuples():
            loc = locate_sessions(idx, r.report_date, r.timing)
            if loc is None:
                continue
            _pre, day0, rs = loc
            entry = rs - days_before
            last = day0 + max(HORIZONS.values())
            if entry < 0 or last >= len(idx):
                continue
            row = {
                "ticker": t,
                "report_date": r.report_date,
                "timing": r.timing,
                "entry_date": idx[entry],
                "day0_date": idx[day0],
                "exit_date": idx[last],
                "surprise_pct": r.surprise_pct,
            }
            for h, k in HORIZONS.items():
                ex = idx[day0 + k]
                ret = (adj.iloc[day0 + k] / adj.iloc[entry] - 1) * 100
                row[f"ret_{h}"] = ret
                if bench is not None and idx[entry] in bench.index and ex in bench.index:
                    b = (bench["Adj Close"].loc[ex] / bench["Adj Close"].loc[idx[entry]] - 1) * 100
                    row[f"xret_{h}"] = ret - b
                else:
                    row[f"xret_{h}"] = np.nan
            rows.append(row)
    return pd.DataFrame(rows)


def score_events(ctx: DataContext, events: pd.DataFrame, factors, progress=True) -> pd.DataFrame:
    out = events.copy()
    for f in factors:
        out[f.key] = np.nan
    iterator = list(out.index)
    if progress:
        from rich.progress import track

        iterator = track(iterator, description="Scoring events point-in-time...")
    for i in iterator:
        t, as_of = out.at[i, "ticker"], out.at[i, "entry_date"]
        for f in factors:
            res = f.evaluate(t, as_of)
            if res.score is not None:
                out.at[i, f.key] = res.score
    return out


def fmt_table(df: pd.DataFrame, floatfmt: str = "{:.2f}") -> str:
    """Markdown table without requiring the 'tabulate' package."""
    if df is None or df.empty:
        return "_(no data)_\n"
    cols = list(df.columns)
    lines = ["| " + " | ".join(map(str, cols)) + " |", "|" + "|".join("---" for _ in cols) + "|"]
    for i in range(len(df)):
        cells = []
        for c in cols:
            v = df[c].iloc[i]  # column-wise access keeps ints as ints
            if isinstance(v, (float, np.floating)):
                cells.append("" if pd.isna(v) else floatfmt.format(v))
            else:
                cells.append(str(v))
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def build_report(cfg, scored: pd.DataFrame, pit_factors, excluded, tickers, start, oos, folds) -> str:
    th = cfg["thresholds"]
    keys = [f.key for f in pit_factors]
    names = {f.key: f.name for f in pit_factors}
    rets = {"1d": "xret_1d", "5d": "xret_5d"}
    md = []
    md.append("# Pre-earnings score - backtest report\n")
    md.append(f"_{DISCLAIMER}_\n")
    md.append(
        f"- Tickers ({len(tickers)}): {', '.join(tickers)}\n"
        f"- Events scored: {len(scored)}  (from {start:%Y-%m-%d}; entry = close {cfg['backtest']['days_before']} "
        f"trading days before the report session)\n"
        f"- Returns: '1d' = entry -> close of first post-report session; '5d' = entry -> 5th post-report close. "
        f"Statistics use returns in EXCESS of {cfg['backtest']['benchmark']} unless labelled raw.\n"
    )
    md.append("## Point-in-time coverage\n")
    for f in pit_factors:
        cov = scored[f.key].notna().mean() * 100 if len(scored) else 0
        md.append(f"- **{f.name}** ({f.point_in_time.value}) - scored for {cov:.0f}% of events. {f.pit_note}")
    for f in excluded:
        md.append(f"- **{f.name}** - **EXCLUDED**: {f.pit_note}")
    md.append(
        "\n> The backtest composite uses only the factors above, re-weighted. It validates those factors, "
        "not the full live 8-factor score.\n"
    )

    md.append("## 1. Equal-weight composite (full sample)\n")
    md.append(
        "Equal weights involve no fitting, so the full sample is a fair test for them. "
        "The CIs are bootstrap 95% intervals on the mean.\n"
    )
    for h, rc in rets.items():
        md.append(f"### Horizon {h} (excess return %)\n")
        md.append(fmt_table(bucket_stats(scored["composite_eq"], scored[rc], th, cfg["backtest"]["bootstrap_samples"])))
        hr = recommendation_hit_rate(scored["composite_eq"], scored[rc], th)
        md.append(
            f"BUY hit rate {hr['buy_hit_%']:.1f}% (n={hr['buy_n']}), AVOID hit rate {hr['avoid_hit_%']:.1f}% "
            f"(n={hr['avoid_n']}), combined {hr['combined_hit_%']:.1f}%. "
            f"Base rate (share of all events up): {hr['base_rate_up_%']:.1f}%.\n"
        )
    md.append("### Raw (not market-adjusted) 5d returns by bucket\n")
    md.append(fmt_table(bucket_stats(scored["composite_eq"], scored["ret_5d"], th, cfg["backtest"]["bootstrap_samples"])))

    md.append("## 2. Does each factor predict anything? (full sample)\n")
    md.append(
        "IC = Spearman rank correlation between score and excess return (|IC| > 0.05 is notable for "
        "single-event signals; |t| > 2 is roughly significant). hit% = share of events where "
        "score>50 matched an up move (or <50 a down move). spread% = mean return of top-third scores "
        "minus bottom-third.\n"
    )
    cols = {names[k]: k for k in keys}
    cols["Equal-weight composite"] = "composite_eq"
    md.append(fmt_table(signal_summary(scored, cols, rets), "{:.3f}"))

    md.append("## 3. Walk-forward (out of sample)\n")
    if oos.empty:
        md.append("_Not enough years of events for walk-forward._\n")
    else:
        md.append(
            f"Expanding window, yearly test folds, first test year needs {cfg['backtest']['min_train_years']} "
            f"prior years. Training rows must have their exit date before the test year starts. "
            f"IC weights = max(train IC on 5d excess, 0). OOS events: {len(oos)} "
            f"({int(oos['year'].min())}-{int(oos['year'].max())}).\n"
        )
        cols = {"Equal-weight composite": "composite_eq", "IC-weighted composite": "composite_ic"}
        cols.update({names[k]: k for k in keys})
        md.append(fmt_table(signal_summary(oos, cols, rets), "{:.3f}"))
        for label, col in (("Equal-weight", "composite_eq"), ("IC-weighted", "composite_ic")):
            hr = recommendation_hit_rate(oos[col], oos["xret_5d"], th)
            md.append(
                f"- {label} OOS, 5d: BUY hit {hr['buy_hit_%']:.1f}% (n={hr['buy_n']}), AVOID hit "
                f"{hr['avoid_hit_%']:.1f}% (n={hr['avoid_n']}), base rate up {hr['base_rate_up_%']:.1f}%"
            )
        md.append("\n### OOS buckets, equal-weight composite, 5d excess\n")
        md.append(fmt_table(bucket_stats(oos["composite_eq"], oos["xret_5d"], th, cfg["backtest"]["bootstrap_samples"])))
        md.append("### Per-fold training IC and learned weights\n")
        md.append(fmt_table(folds, "{:.3f}"))

    md.append("## Caveats\n")
    md.append(
        "- Survivorship bias: the ticker list is today's survivors.\n"
        "- Peer lists and sector classification are today's, applied to the past.\n"
        "- EPS estimates in the history are the final pre-report consensus (Yahoo/Alpha Vantage), "
        "which is known by the entry date in practice but is not a timestamped snapshot.\n"
        "- Report timing (before/after market) comes from vendor data; mislabelled timings blur 1d returns.\n"
        "- No transaction costs or slippage. Overlapping events (same dates, many tickers) are correlated, "
        "so the effective sample size is smaller than n.\n"
    )
    return "\n".join(md)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Point-in-time backtest of the pre-earnings score")
    ap.add_argument("tickers", nargs="*")
    ap.add_argument("--tickers-file")
    ap.add_argument("--config", "-c")
    ap.add_argument("--start", help="First report date (YYYY-MM-DD)")
    ap.add_argument("--days-before", type=int)
    ap.add_argument("--rescore", action="store_true", help="Ignore cached event scores")
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING,
                        format="%(levelname)s %(name)s: %(message)s")
    if not args.verbose:
        logging.getLogger("yfinance").setLevel(logging.CRITICAL)

    cfg = load_config(args.config)
    bt = cfg["backtest"]
    tickers = [t.upper() for t in args.tickers] or read_watchlist(
        args.tickers_file or str(resolve_path(cfg, bt["tickers_file"]))
    )
    start = pd.Timestamp(args.start or bt["start_date"])
    days_before = int(args.days_before or bt["days_before"])

    from rich.console import Console
    from rich.markdown import Markdown

    console = Console()
    ctx = DataContext(cfg)
    pit_factors = build_factors(ctx, include_pit=(PIT.FULL, PIT.PARTIAL))
    excluded = [cls(ctx) for cls in FACTOR_CLASSES if cls.point_in_time == PIT.NONE]
    for f in excluded:
        console.print(f"[yellow]Excluding {f.name} from backtest: {f.pit_note}[/yellow]")

    results_dir = resolve_path(cfg, cfg["output"]["results_dir"])
    results_dir.mkdir(parents=True, exist_ok=True)
    cache_file = results_dir / f"backtest_events_{days_before}d.pkl"

    with console.status("Loading prices and earnings history..."):
        events = build_event_table(ctx, tickers, start, days_before)
    if events.empty:
        console.print("[red]No events found - check data sources / API keys.[/red]")
        return 1
    console.print(f"{len(events)} earnings events across {events['ticker'].nunique()} tickers")

    keys = [f.key for f in pit_factors]
    scored = None
    if cache_file.exists() and not args.rescore:
        prev = pd.read_pickle(cache_file)
        if set(keys) <= set(prev.columns):
            merged = events.merge(prev[["ticker", "report_date"] + keys], on=["ticker", "report_date"], how="left")
            todo = merged[keys].isna().all(axis=1)
            if todo.any():
                merged.loc[todo, keys] = score_events(ctx, events[todo.values], pit_factors)[keys].values
            scored = merged
    if scored is None:
        scored = score_events(ctx, events, pit_factors)
    scored.to_pickle(cache_file)

    weights = {k: cfg["weights"].get(k, 0) for k in keys}
    scored["composite_eq"] = weighted_composite(scored, keys, weights, min_factors=3)
    oos, folds = walk_forward(scored, keys, weights, "xret_5d", int(bt["min_train_years"]), min_factors=3)

    report = build_report(cfg, scored, pit_factors, excluded, tickers, start, oos, folds)
    stamp = pd.Timestamp.now().strftime("%Y%m%d_%H%M%S")
    md_path = results_dir / f"backtest_{stamp}.md"
    md_path.write_text(report, encoding="utf-8")
    scored.to_csv(results_dir / f"backtest_events_{stamp}.csv", index=False)
    console.print(Markdown(report))
    console.print(f"\nSaved {md_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
