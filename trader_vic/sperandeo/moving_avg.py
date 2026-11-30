"""Rule 7 - Moving-average check.

Price vs the 200-day MA on daily bars and the 10-week MA on weekly bars.
Sperandeo uses moving averages only to *confirm* what the swing structure
says, never as a signal on their own, so this module returns a verdict of
"confirms", "contradicts" or "neutral" relative to a given trend direction.
"""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd


@dataclass
class MACheck:
    name: str
    price: float
    ma: float | None
    slope: str            # "rising", "falling", "flat" or "n/a"
    position: str         # "above", "below" or "n/a"

    def verdict(self, trend: str) -> str:
        if self.ma is None or trend not in ("up", "down"):
            return "neutral"
        want_pos, want_slope = ("above", "rising") if trend == "up" else ("below", "falling")
        if self.position == want_pos and self.slope == want_slope:
            return "confirms"
        if self.position != want_pos and self.slope not in (want_slope, "flat"):
            return "contradicts"
        return "neutral"

    def explain(self, trend: str) -> str:
        if self.ma is None:
            return f"{self.name}: not enough history."
        if trend not in ("up", "down"):
            return f"{self.name} {self.ma:.2f} ({self.slope}); price {self.price:.2f} is {self.position} it; no trend to confirm."
        pct = self.price / self.ma - 1
        return (f"{self.name} {self.ma:.2f} ({self.slope}); price {self.price:.2f} is {self.position} it "
                f"({pct:+.1%}) -> {_VERB[self.verdict(trend)]} the {trend}trend (confirmation only, not a signal).")


_VERB = {"confirms": "confirms", "contradicts": "contradicts", "neutral": "is neutral on"}


def to_weekly(df: pd.DataFrame) -> pd.DataFrame:
    agg = {"Open": "first", "High": "max", "Low": "min", "Close": "last"}
    if "Volume" in df:
        agg["Volume"] = "sum"
    return df.resample("W-FRI").agg(agg).dropna(subset=["Close"])


def _slope(ma: pd.Series, lookback: int, flat_tol: float) -> str:
    ma = ma.dropna()
    if len(ma) <= lookback:
        return "n/a"
    ch = ma.iloc[-1] / ma.iloc[-1 - lookback] - 1
    if abs(ch) < flat_tol:
        return "flat"
    return "rising" if ch > 0 else "falling"


def ma_check(close: pd.Series, period: int, name: str, slope_lookback: int, flat_tol: float = 0.002) -> MACheck:
    ma = close.rolling(period).mean()
    last = ma.iloc[-1] if len(ma) else float("nan")
    price = float(close.iloc[-1])
    if pd.isna(last):
        return MACheck(name, price, None, "n/a", "n/a")
    return MACheck(name, price, float(last), _slope(ma, slope_lookback, flat_tol),
                   "above" if price > last else "below")


def daily_200(df: pd.DataFrame) -> MACheck:
    return ma_check(df["Close"], 200, "200-day MA", slope_lookback=20)


def weekly_10(df: pd.DataFrame) -> MACheck:
    return ma_check(to_weekly(df)["Close"], 10, "10-week MA", slope_lookback=4)
