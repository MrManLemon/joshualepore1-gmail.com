"""Rule 1 - Swing detection.

A *minor* swing high is a bar whose high is the highest high of the
``lookback`` bars on each side of it (a minor swing low is the mirror image).
Everything else in the package is built on these pivots.

Higher trend levels are derived from the level below ("swings of swings"):
an *intermediate* swing high is a minor swing high that stands above the
``window`` minor swing highs on each side of it, and a *primary* swing high is
the same thing one level up.  This keeps every level anchored on real minor
pivots, as Sperandeo draws them, instead of on arbitrary percentage filters.

Every swing carries ``confirmed_idx``: the first bar on which the swing could
be known in real time.  The backtester relies on this to avoid look-ahead.

The tail of the series (after the last confirmed swing) is summarised by a
*provisional* swing: the most extreme price reached since the last confirmed
pivot.  It is what a trader would call "the high so far" of a move that has
not yet been confirmed by a turn.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Literal

import numpy as np
import pandas as pd

Kind = Literal["H", "L"]
LEVELS = ("minor", "intermediate", "primary")


@dataclass(frozen=True)
class Swing:
    idx: int                 # positional index in the price frame
    date: pd.Timestamp
    price: float
    kind: Kind               # "H" swing high, "L" swing low
    confirmed_idx: int       # first bar on which this pivot is knowable
    provisional: bool = False

    @property
    def is_high(self) -> bool:
        return self.kind == "H"

    def __str__(self) -> str:  # pragma: no cover - cosmetic
        tag = " (provisional)" if self.provisional else ""
        return f"{'High' if self.is_high else 'Low'} {self.price:.2f} on {self.date:%Y-%m-%d}{tag}"


def _alternate(swings: list[Swing]) -> list[Swing]:
    """Force strict H/L alternation, keeping the more extreme of any run of
    same-kind pivots (the higher high / the lower low)."""
    out: list[Swing] = []
    for s in sorted(swings, key=lambda s: (s.idx, 0 if s.kind == "L" else 1)):
        if out and out[-1].kind == s.kind:
            prev = out[-1]
            better = s.price > prev.price if s.is_high else s.price < prev.price
            if better:
                # the later, more extreme pivot replaces the earlier one; it is
                # known no earlier than either confirmation
                out[-1] = replace(s, confirmed_idx=max(s.confirmed_idx, prev.confirmed_idx))
            continue
        if out and out[-1].idx == s.idx:
            # outside bar that is both a pivot high and low: keep the one that
            # alternates with what came before
            continue
        out.append(s)
    return out


def find_swings(df: pd.DataFrame, lookback: int = 5) -> list[Swing]:
    """Minor swing highs/lows with ``lookback`` bars on each side.

    A swing high needs a high strictly above the ``lookback`` highs before it
    and at least as high as the ``lookback`` highs after it (the strict/loose
    split stops a flat double top from producing two pivots).
    """
    if lookback < 1:
        raise ValueError("lookback must be >= 1")
    high = df["High"].to_numpy(dtype=float)
    low = df["Low"].to_numpy(dtype=float)
    n = len(df)
    if n < 2 * lookback + 1:
        return []
    dates = df.index
    win = 2 * lookback + 1
    hw = np.lib.stride_tricks.sliding_window_view(high, win)
    lw = np.lib.stride_tricks.sliding_window_view(low, win)
    centre_h = hw[:, lookback]
    centre_l = lw[:, lookback]
    is_h = (centre_h > hw[:, :lookback].max(axis=1)) & (centre_h >= hw[:, lookback + 1:].max(axis=1))
    is_l = (centre_l < lw[:, :lookback].min(axis=1)) & (centre_l <= lw[:, lookback + 1:].min(axis=1))
    raw: list[Swing] = []
    for j in np.flatnonzero(is_h):
        i = int(j + lookback)
        raw.append(Swing(i, dates[i], float(high[i]), "H", i + lookback))
    for j in np.flatnonzero(is_l):
        i = int(j + lookback)
        raw.append(Swing(i, dates[i], float(low[i]), "L", i + lookback))
    return _alternate(raw)


def higher_level(swings: list[Swing], window: int = 1) -> list[Swing]:
    """Derive the next trend level up from a list of (alternating) swings."""
    out: list[Swing] = []
    for kind in ("H", "L"):
        same = [s for s in swings if s.kind == kind and not s.provisional]
        prices = np.array([s.price for s in same])
        for j in range(window, len(same) - window):
            left = prices[j - window:j]
            right = prices[j + 1:j + 1 + window]
            p = prices[j]
            ok = (p > left.max() and p >= right.max()) if kind == "H" else (p < left.min() and p <= right.min())
            if ok:
                # knowable once the confirming same-kind swing on the right is known
                conf = same[j + window].confirmed_idx
                out.append(replace(same[j], confirmed_idx=conf))
    return _alternate(out)


def add_provisional(df: pd.DataFrame, swings: list[Swing]) -> list[Swing]:
    """Append the unconfirmed tail as provisional swing(s).

    If the last confirmed pivot is a high and price has since traded above it,
    the trend simply extended: the high is moved forward (provisional) and the
    low since that new high becomes the provisional low.  Otherwise the most
    extreme opposite price since the last pivot is the provisional swing.
    """
    if not swings:
        return list(swings)
    out = list(swings)
    high = df["High"].to_numpy(dtype=float)
    low = df["Low"].to_numpy(dtype=float)
    n = len(df)
    last = out[-1]
    if last.idx >= n - 1:
        return out
    tail = slice(last.idx + 1, n)
    if last.is_high:
        j = int(np.argmax(high[tail])) + last.idx + 1
        if high[j] > last.price:
            out[-1] = Swing(j, df.index[j], float(high[j]), "H", n - 1, provisional=True)
            last = out[-1]
            if j >= n - 1:
                return out
        k = int(np.argmin(low[last.idx + 1:])) + last.idx + 1
        out.append(Swing(k, df.index[k], float(low[k]), "L", n - 1, provisional=True))
    else:
        j = int(np.argmin(low[tail])) + last.idx + 1
        if low[j] < last.price:
            out[-1] = Swing(j, df.index[j], float(low[j]), "L", n - 1, provisional=True)
            last = out[-1]
            if j >= n - 1:
                return out
        k = int(np.argmax(high[last.idx + 1:])) + last.idx + 1
        out.append(Swing(k, df.index[k], float(high[k]), "H", n - 1, provisional=True))
    return out


@dataclass
class SwingSet:
    """Swings at all three trend levels, each with a provisional tail."""
    minor: list[Swing]
    intermediate: list[Swing]
    primary: list[Swing]

    def level(self, name: str) -> list[Swing]:
        if name not in LEVELS:
            raise ValueError(f"unknown level {name!r}; use one of {LEVELS}")
        return getattr(self, name)


def build_swing_set(
    df: pd.DataFrame,
    lookback: int = 5,
    intermediate_window: int = 1,
    primary_window: int = 2,
) -> SwingSet:
    minor = find_swings(df, lookback)
    inter = higher_level(minor, intermediate_window)
    prim = higher_level(inter, primary_window)
    return SwingSet(
        minor=add_provisional(df, minor),
        intermediate=add_provisional(df, inter),
        primary=add_provisional(df, prim),
    )


def confirmed_as_of(swings: list[Swing], t: int) -> list[Swing]:
    """Swings knowable on bar ``t`` (no look-ahead)."""
    return [s for s in swings if s.confirmed_idx <= t and not s.provisional]
