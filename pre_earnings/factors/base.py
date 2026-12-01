"""Common factor interface.

Every factor implements:
    get_data(ticker, as_of_date) -> dict | None   # only data known at the close of as_of_date
    score(data) -> (float 0-100 | None, explanation)

score() returns None when the data is insufficient; the composite then drops the factor
and re-normalizes the remaining weights. 50 means neutral.
"""
from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum

log = logging.getLogger(__name__)


class PIT(str, Enum):
    FULL = "full"        # all inputs are available historically -> fully backtestable
    PARTIAL = "partial"  # some sub-signals are current-only and are skipped when as_of < today
    NONE = "none"        # current-only data -> excluded from the backtest


@dataclass
class FactorResult:
    key: str
    name: str
    score: float | None
    explanation: str
    flags: list[str] = field(default_factory=list)
    details: dict | None = None  # optional extra facts for display (not used in scoring)

    @property
    def available(self) -> bool:
        return self.score is not None


class Factor(ABC):
    key: str = ""
    name: str = ""
    point_in_time: PIT = PIT.FULL
    pit_note: str = ""

    def __init__(self, ctx=None, config: dict | None = None):
        self.ctx = ctx
        full_cfg = config if config is not None else (ctx.cfg if ctx is not None else {})
        self.cfg = (full_cfg.get("factors", {}) or {}).get(self.key, {}) if full_cfg else {}

    @abstractmethod
    def get_data(self, ticker: str, as_of_date=None) -> dict | None: ...

    @abstractmethod
    def score(self, data: dict | None) -> tuple[float | None, str]: ...

    def details(self, data: dict | None) -> dict | None:
        """Optional display-only facts derived from data. Default: none."""
        return None

    def evaluate(self, ticker: str, as_of_date=None) -> FactorResult:
        """get_data + score, never raising: failures become a dropped factor with a flag."""
        try:
            data = self.get_data(ticker, as_of_date)
        except Exception as exc:  # noqa: BLE001
            log.warning("%s get_data failed for %s: %s", self.key, ticker, exc)
            return FactorResult(self.key, self.name, None, f"Data error: {exc}"[:160], ["data error"])
        try:
            s, expl = self.score(data)
        except Exception as exc:  # noqa: BLE001
            log.warning("%s score failed for %s: %s", self.key, ticker, exc)
            return FactorResult(self.key, self.name, None, f"Scoring error: {exc}"[:160], ["scoring error"])
        flags = list((data or {}).get("_flags", [])) if isinstance(data, dict) else []
        if s is None:
            flags.append("missing data")
        else:
            s = float(max(0.0, min(100.0, s)))
        try:
            det = self.details(data) if data else None
        except Exception:  # noqa: BLE001 - display extras must never break scoring
            det = None
        return FactorResult(self.key, self.name, s, expl, flags, det)
