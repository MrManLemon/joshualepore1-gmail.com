"""Thin data-source wrappers. Every client returns None on failure (never raises)."""
from __future__ import annotations

import logging
import random
import time
from typing import Any, Callable

log = logging.getLogger(__name__)


def with_retries(fn: Callable[[], Any], attempts: int = 3, base_delay: float = 1.5, label: str = "") -> Any:
    """Call fn(); on exception retry with exponential backoff + jitter. Returns None if all fail."""
    for i in range(attempts):
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001 - data sources raise all sorts of things
            msg = str(exc)
            rate_limited = "rate" in msg.lower() or "429" in msg or "Too Many" in msg
            if i == attempts - 1:
                log.warning("%s failed after %d attempts: %s", label or fn, attempts, msg[:200])
                return None
            delay = base_delay * (2**i) * (3 if rate_limited else 1) + random.uniform(0, 0.5)
            log.debug("%s failed (%s); retrying in %.1fs", label, msg[:120], delay)
            time.sleep(delay)
    return None


def to_vendor_symbol(symbol: str) -> str:
    """Yahoo uses BRK-B; Alpaca/Finnhub/Alpha Vantage use BRK.B."""
    return symbol.replace("-", ".")
