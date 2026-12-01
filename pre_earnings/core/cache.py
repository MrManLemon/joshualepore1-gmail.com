"""Tiny on-disk cache for API responses (pickle files keyed by a hash of the request).

Failures (None) are never cached, so a transient error does not stick. Empty results
(e.g. an empty news list) are cached, because "no news" is a valid answer.
"""
from __future__ import annotations

import hashlib
import logging
import os
import pickle
import threading
import time
from pathlib import Path
from typing import Any, Callable

log = logging.getLogger(__name__)


class DiskCache:
    def __init__(self, root: str | os.PathLike, enabled: bool = True):
        self.root = Path(root)
        self.enabled = enabled

    def _path(self, namespace: str, key: str) -> Path:
        digest = hashlib.sha1(key.encode("utf-8")).hexdigest()[:24]
        safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in key)[:60]
        return self.root / namespace / f"{safe}_{digest}.pkl"

    def get_or_fetch(
        self,
        namespace: str,
        key: str,
        fetch: Callable[[], Any],
        ttl_hours: float | None,
    ) -> Any:
        """Return cached value if fresh, otherwise call fetch() and store it.

        ttl_hours=None means the entry never expires (use for immutable historical data).
        """
        path = self._path(namespace, key)
        if self.enabled and path.exists():
            age_h = (time.time() - path.stat().st_mtime) / 3600.0
            if ttl_hours is None or age_h < ttl_hours:
                try:
                    with open(path, "rb") as fh:
                        return pickle.load(fh)
                except Exception as exc:  # corrupt file: refetch
                    log.debug("cache read failed for %s: %s", path, exc)
        value = fetch()
        if value is not None and self.enabled:
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                tmp = path.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")  # unique per writer
                with open(tmp, "wb") as fh:
                    pickle.dump(value, fh)
                os.replace(tmp, path)
            except Exception as exc:
                log.debug("cache write failed for %s: %s", path, exc)
        return value


class NullCache(DiskCache):
    """Cache that never stores anything (used by --no-cache and tests)."""

    def __init__(self):
        super().__init__(root=".", enabled=False)
