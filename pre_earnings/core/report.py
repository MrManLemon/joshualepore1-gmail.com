"""Console table and CSV output."""
from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

from core.calendar import NextEarnings
from core.composite import CompositeResult

DISCLAIMER = (
    "For informational and educational purposes only - not financial advice. "
    "Scores are heuristic, built on free data that can be wrong or stale. Do your own research."
)

REC_STYLE = {"BUY": "bold green", "HOLD": "bold yellow", "AVOID": "bold red", "INSUFFICIENT DATA": "bold magenta"}


@dataclass
class TickerReport:
    ticker: str
    as_of: pd.Timestamp
    composite: CompositeResult
    next_earnings: NextEarnings | None
    days_until: int | None
    warnings: list[str] = field(default_factory=list)


def print_report(rep: TickerReport, console=None) -> None:
    from rich.console import Console
    from rich.table import Table

    console = console or Console()
    c = rep.composite
    title = f"{rep.ticker} - pre-earnings score (as of {rep.as_of:%Y-%m-%d})"
    t = Table(title=title, show_lines=False, expand=True)
    t.add_column("Factor", no_wrap=True)
    t.add_column("Score", justify="right")
    t.add_column("Weight", justify="right")
    t.add_column("Contrib", justify="right")
    t.add_column("Explanation", ratio=1)
    for r in c.rows:
        if r.score is None:
            t.add_row(r.name, "[dim]-[/dim]", "[dim]dropped[/dim]", "[dim]-[/dim]", f"[dim]{r.explanation}[/dim]")
        else:
            style = "green" if r.score >= 60 else "red" if r.score < 40 else ""
            t.add_row(
                r.name,
                f"[{style}]{r.score:.0f}[/{style}]" if style else f"{r.score:.0f}",
                f"{r.effective_weight * 100:.1f}%",
                f"{r.contribution:.1f}",
                r.explanation,
            )
    console.print(t)
    score_txt = "n/a" if c.score is None else f"{c.score:.1f}"
    style = REC_STYLE.get(c.recommendation, "bold")
    console.print(f"  Composite: [bold]{score_txt}[/bold] / 100   ->   [{style}]{c.recommendation}[/{style}]")
    ne = rep.next_earnings
    if ne and ne.date is not None:
        conf = "confirmed" if ne.confirmed else "UNCONFIRMED"
        console.print(
            f"  Next earnings: {ne.date:%Y-%m-%d} ({ne.timing}, {conf}) - {rep.days_until} day(s) away"
        )
    for f in c.flags:
        console.print(f"  [yellow]! {f}[/yellow]")
    for w in rep.warnings:
        console.print(f"  [bold yellow]WARNING: {w}[/bold yellow]")
    console.print(f"  [dim italic]{DISCLAIMER}[/dim italic]\n")


def report_to_row(rep: TickerReport, run_ts: pd.Timestamp) -> dict:
    c = rep.composite
    ne = rep.next_earnings
    row = {
        "run_timestamp": run_ts.strftime("%Y-%m-%d %H:%M:%S"),
        "ticker": rep.ticker,
        "as_of": rep.as_of.strftime("%Y-%m-%d"),
        "next_earnings": ne.date.strftime("%Y-%m-%d") if ne and ne.date is not None else "",
        "earnings_timing": ne.timing if ne else "",
        "earnings_confirmed": ne.confirmed if ne else "",
        "days_until_earnings": rep.days_until if rep.days_until is not None else "",
        "composite": round(c.score, 2) if c.score is not None else "",
        "recommendation": c.recommendation,
    }
    for r in c.rows:
        row[f"{r.key}_score"] = round(r.score, 2) if r.score is not None else ""
        row[f"{r.key}_weight"] = round(r.effective_weight, 4)
        row[f"{r.key}_contrib"] = round(r.contribution, 2)
        row[f"{r.key}_explanation"] = r.explanation
    row["flags"] = " | ".join(c.flags + rep.warnings)
    row["disclaimer"] = "Informational only, not financial advice"
    return row


def write_csv(rows: list[dict], results_dir: Path, run_ts: pd.Timestamp) -> tuple[Path, Path]:
    """Write a per-run file and append to score_history.csv (for tracking over time)."""
    results_dir.mkdir(parents=True, exist_ok=True)
    run_path = results_dir / f"scores_{run_ts:%Y%m%d_%H%M%S}.csv"
    df = pd.DataFrame(rows)
    df.to_csv(run_path, index=False, quoting=csv.QUOTE_MINIMAL)
    hist_path = results_dir / "score_history.csv"
    if hist_path.exists():
        old = pd.read_csv(hist_path, dtype=str)
        df = pd.concat([old, df.astype(str)], ignore_index=True)
    df.to_csv(hist_path, index=False)
    return run_path, hist_path
