"""Helpers that map raw values onto the 0-100 scale (50 = neutral)."""
from __future__ import annotations

import math
from typing import Iterable


def is_num(x) -> bool:
    try:
        return x is not None and not math.isnan(float(x)) and not math.isinf(float(x))
    except (TypeError, ValueError):
        return False


def clip(x: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, x))


def centered(x: float, scale: float) -> float:
    """50 + 50*tanh(x/scale): x=0 -> 50, x=scale -> ~88, x=-scale -> ~12. Never hits 0/100."""
    if scale <= 0:
        raise ValueError("scale must be positive")
    return 50.0 + 50.0 * math.tanh(x / scale)


def linear(x: float, x_at_0: float, x_at_100: float) -> float:
    """Linear map with x_at_0 -> 0 and x_at_100 -> 100, clipped."""
    if x_at_100 == x_at_0:
        return 50.0
    return clip((x - x_at_0) / (x_at_100 - x_at_0) * 100.0)


def weighted_mean(pairs: Iterable[tuple[float | None, float]]) -> float | None:
    """Weighted mean that skips None/NaN values and re-normalizes the remaining weights."""
    good = [(float(s), float(w)) for s, w in pairs if is_num(s) and w and w > 0]
    if not good:
        return None
    total = sum(w for _, w in good)
    return sum(s * w for s, w in good) / total


def fmt_pct(x: float | None, digits: int = 1, sign: bool = True) -> str:
    if not is_num(x):
        return "n/a"
    return f"{x:+.{digits}f}%" if sign else f"{x:.{digits}f}%"
