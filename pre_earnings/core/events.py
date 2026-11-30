"""Earnings events: merge sources, classify report timing, and measure price reactions.

Timing conventions (all times America/New_York):
  BMO      before 09:30  -> first session that reflects the report (day0) = report date
  DMH      09:30-16:00   -> treated like BMO (day0 = report date)
  AMC      at/after 16:00 -> day0 = next session after the report date
  UNKNOWN  (Yahoo shows midnight when the time is unknown) -> we use a 2-session window:
           pre = last close before the report date, day0 = session after the report date.
           This always contains the reaction, at the cost of one extra day of noise.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

EVENT_COLS = ["report_date", "timing", "eps_est", "eps_act", "source"]


def timing_from_ts(ts: pd.Timestamp) -> str:
    if ts.hour == 0 and ts.minute == 0:
        return "UNKNOWN"
    minutes = ts.hour * 60 + ts.minute
    if minutes < 9 * 60 + 30:
        return "BMO"
    if minutes >= 16 * 60:
        return "AMC"
    return "DMH"


def yf_to_events(df: pd.DataFrame | None) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame(columns=EVENT_COLS)
    out = pd.DataFrame(
        {
            "report_date": pd.to_datetime(df["ts"]).dt.normalize(),
            "timing": [timing_from_ts(t) for t in pd.to_datetime(df["ts"])],
            "eps_est": df["eps_est"].astype(float),
            "eps_act": df["eps_act"].astype(float),
            "source": "yfinance",
        }
    )
    return out.sort_values("report_date").reset_index(drop=True)


def av_to_events(df: pd.DataFrame | None) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame(columns=EVENT_COLS)
    out = df[["report_date", "timing", "eps_est", "eps_act"]].copy()
    out["source"] = "alphavantage"
    return out.sort_values("report_date").reset_index(drop=True)


def merge_events(primary: pd.DataFrame, secondary: pd.DataFrame, tolerance_days: int = 3) -> pd.DataFrame:
    """Union of two event lists. Rows within `tolerance_days` are the same event:
    primary values win, secondary fills gaps (including UNKNOWN timing)."""
    if primary is None or primary.empty:
        base = secondary.copy() if secondary is not None else pd.DataFrame(columns=EVENT_COLS)
        return base.sort_values("report_date").reset_index(drop=True)
    base = primary.copy().reset_index(drop=True)
    extra = []
    if secondary is not None and not secondary.empty:
        for _, row in secondary.iterrows():
            diffs = (base["report_date"] - row["report_date"]).abs()
            j = diffs.idxmin()
            if diffs[j] <= pd.Timedelta(days=tolerance_days):
                for col in ("eps_est", "eps_act"):
                    if pd.isna(base.at[j, col]) and not pd.isna(row[col]):
                        base.at[j, col] = row[col]
                if base.at[j, "timing"] == "UNKNOWN" and row["timing"] != "UNKNOWN":
                    base.at[j, "timing"] = row["timing"]
            else:
                extra.append(row)
    if extra:
        base = pd.concat([base, pd.DataFrame(extra)], ignore_index=True)
    return base.sort_values("report_date").reset_index(drop=True)[EVENT_COLS]


def surprise_pct(est, act) -> float:
    if pd.isna(est) or pd.isna(act) or est == 0:
        return float("nan")
    return float((act - est) / abs(est) * 100.0)


def locate_sessions(index: pd.DatetimeIndex, report_date: pd.Timestamp, timing: str):
    """Return (pre_idx, day0_idx, report_session_idx) positions in `index`, or None.

    report_session_idx = first session on/after the report date.
    """
    rs = int(index.searchsorted(report_date, side="left"))
    if rs >= len(index):
        return None
    on_session = index[rs] == report_date
    if timing in ("BMO", "DMH"):
        pre, day0 = rs - 1, rs
    elif timing == "AMC":
        pre, day0 = (rs, rs + 1) if on_session else (rs - 1, rs)
    else:  # UNKNOWN: widen to cover both possibilities
        pre, day0 = rs - 1, (rs + 1 if on_session else rs)
    if pre < 0 or day0 >= len(index):
        return None
    return pre, day0, rs


def attach_reactions(events: pd.DataFrame, prices: pd.DataFrame | None, bench: pd.DataFrame | None = None) -> pd.DataFrame:
    """Add pre_date, day0_date, reaction_pct (and excess vs benchmark) to each event.

    Events whose reaction session is not yet in `prices` get NaT/NaN.
    """
    ev = events.copy()
    ev["surprise_pct"] = [surprise_pct(e, a) for e, a in zip(ev["eps_est"], ev["eps_act"])]
    ev["pre_date"] = pd.NaT
    ev["day0_date"] = pd.NaT
    ev["reaction_pct"] = np.nan
    ev["excess_reaction_pct"] = np.nan
    if prices is None or prices.empty or ev.empty:
        return ev
    px = prices["Adj Close"]
    idx = prices.index
    bpx = bench["Adj Close"] if bench is not None and not bench.empty else None
    for i, row in ev.iterrows():
        loc = locate_sessions(idx, row["report_date"], row["timing"])
        if loc is None:
            continue
        pre, day0, _ = loc
        ev.at[i, "pre_date"] = idx[pre]
        ev.at[i, "day0_date"] = idx[day0]
        r = (px.iloc[day0] / px.iloc[pre] - 1.0) * 100.0
        ev.at[i, "reaction_pct"] = r
        if bpx is not None and idx[pre] in bpx.index and idx[day0] in bpx.index:
            br = (bpx.loc[idx[day0]] / bpx.loc[idx[pre]] - 1.0) * 100.0
            ev.at[i, "excess_reaction_pct"] = r - br
    return ev
