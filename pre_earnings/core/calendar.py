"""Next earnings date, with a confirmed/unconfirmed flag and a short-notice warning."""
from __future__ import annotations

import logging
from dataclasses import dataclass, field

import pandas as pd

from core.events import timing_from_ts

log = logging.getLogger(__name__)


@dataclass
class NextEarnings:
    date: pd.Timestamp | None
    confirmed: bool = False
    timing: str = "UNKNOWN"
    sources: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def days_until(self, today: pd.Timestamp) -> int | None:
        return None if self.date is None else int((self.date.normalize() - today.normalize()).days)


def _from_unix(x) -> pd.Timestamp | None:
    try:
        return pd.Timestamp(int(x), unit="s", tz="UTC").tz_convert("America/New_York").tz_localize(None)
    except (TypeError, ValueError):
        return None


def next_earnings(ctx, symbol: str) -> NextEarnings:
    today = ctx.today
    cands: list[tuple[pd.Timestamp, str]] = []  # (timestamp, source)
    notes: list[str] = []
    estimate_flag = None
    range_given = False

    # 1) Yahoo quote info
    info = ctx.info(symbol)
    info_has_future = False
    for k in ("earningsTimestamp", "earningsTimestampStart"):
        ts = _from_unix(info.get(k)) if info.get(k) else None
        if ts is not None and ts.normalize() >= today:
            cands.append((ts, "yahoo-info"))
            info_has_future = True
            break
    s, e = _from_unix(info.get("earningsTimestampStart")), _from_unix(info.get("earningsTimestampEnd"))
    if s is not None and e is not None and e.normalize() != s.normalize() and e.normalize() >= today:
        range_given = True
    # Yahoo's isEarningsDateEstimate describes the date in the quote. Right after a report
    # that date is the PAST report, so the flag says nothing about the next one.
    if info_has_future and "isEarningsDateEstimate" in info:
        estimate_flag = bool(info.get("isEarningsDateEstimate"))

    # 2) Yahoo calendar
    try:
        cal = ctx.clients.yf.calendar(symbol) or {}
    except Exception:  # noqa: BLE001
        cal = {}
    dates = cal.get("Earnings Date") or []
    if not isinstance(dates, (list, tuple)):
        dates = [dates]
    dates = [pd.Timestamp(d).normalize() for d in dates if d is not None]
    future = [d for d in dates if d >= today]
    if future:
        cands.append((min(future), "yahoo-calendar"))
    if len(dates) > 1 and len({d for d in dates}) > 1:
        range_given = True

    # 3) Yahoo earnings table (has the hour -> BMO/AMC)
    rows = ctx.upcoming_earnings_rows(symbol)
    if rows is not None:
        cands.append((rows["ts"].min(), "yahoo-earnings-table"))

    # 4) Finnhub calendar cross-check
    fh_date = None
    fh_timing = None
    try:
        if ctx.clients.finnhub.enabled:
            lst = ctx.clients.finnhub.earnings_calendar(symbol, today, today + pd.Timedelta(days=120)) or []
            fut = sorted(pd.Timestamp(r["date"]) for r in lst if r.get("date") and pd.Timestamp(r["date"]) >= today)
            if fut:
                fh_date = fut[0]
                hour = next((r.get("hour") for r in lst if pd.Timestamp(r["date"]) == fh_date), "")
                fh_timing = {"bmo": "BMO", "amc": "AMC", "dmh": "DMH"}.get(str(hour).lower())
                cands.append((fh_date, "finnhub"))
    except Exception:  # noqa: BLE001
        pass

    if not cands:
        return NextEarnings(None, False, notes=["No upcoming earnings date found"])

    # Choose the earliest date, preferring a source with a real time-of-day.
    earliest_day = min(ts.normalize() for ts, _ in cands)
    same_day = [(ts, src) for ts, src in cands if ts.normalize() == earliest_day]
    timed = [ts for ts, _ in same_day if not (ts.hour == 0 and ts.minute == 0)]
    timing = timing_from_ts(timed[0]) if timed else (fh_timing or "UNKNOWN")
    sources = sorted({src for _, src in same_day})

    distinct_days = sorted({ts.normalize() for ts, _ in cands})
    disagree = len(distinct_days) > 1 and (distinct_days[-1] - distinct_days[0]).days > 1
    confirmed = True
    if estimate_flag is True:
        confirmed = False
        notes.append("Yahoo marks the date as an estimate")
    if range_given:
        confirmed = False
        notes.append("Only a date range is published")
    if disagree:
        confirmed = False
        notes.append("Sources disagree: " + ", ".join(d.strftime("%Y-%m-%d") for d in distinct_days))
    if estimate_flag is None and fh_date is None:
        confirmed = False
        notes.append("Could not verify confirmation status")
    return NextEarnings(earliest_day, confirmed, timing, sources, notes)


def earnings_warnings(ne: NextEarnings, today: pd.Timestamp, warn_days: int) -> list[str]:
    out = []
    d = ne.days_until(today)
    if d is None:
        out.append("Next earnings date unknown")
        return out
    if d < warn_days:
        out.append(f"Earnings in {d} day(s) - under {warn_days} days; little time for the setup to play out")
    if not ne.confirmed:
        out.append("Earnings date is UNCONFIRMED" + (f" ({'; '.join(ne.notes)})" if ne.notes else ""))
    return out
