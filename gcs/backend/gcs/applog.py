"""Application logging (ring buffer + rotating file) and the operator event timeline."""
from __future__ import annotations

import collections
import logging
import logging.handlers
import threading
import time
from pathlib import Path
from typing import Any

from .hub import Hub
from .store import Store

log = logging.getLogger("gcs")


class RingHandler(logging.Handler):
    def __init__(self, capacity: int = 2000) -> None:
        super().__init__()
        self.records: collections.deque = collections.deque(maxlen=capacity)
        self.counter = 0
        self.lock_ = threading.Lock()

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = record.getMessage()
            if record.exc_info:
                msg += " | " + logging.Formatter().formatException(record.exc_info).splitlines()[-1]
            with self.lock_:
                self.counter += 1
                self.records.append({"id": self.counter, "ts": record.created, "level": record.levelname.lower(),
                                     "logger": record.name, "message": msg})
        except Exception:  # pragma: no cover - logging must never raise
            pass

    def tail(self, limit: int = 300, since_id: int = 0, level: str | None = None) -> list[dict]:
        order = ["debug", "info", "warning", "error", "critical"]
        min_idx = order.index(level) if level in order else 0
        with self.lock_:
            rows = [r for r in self.records if r["id"] > since_id and order.index(r["level"]) >= min_idx]
        return rows[-limit:]


ring = RingHandler()


def setup_logging(data_dir: Path) -> None:
    root = logging.getLogger()
    if any(isinstance(h, RingHandler) for h in root.handlers):
        return
    root.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    fh = logging.handlers.RotatingFileHandler(data_dir / "gcs.log", maxBytes=5_000_000, backupCount=3, encoding="utf-8")
    fh.setFormatter(fmt)
    sh = logging.StreamHandler()
    sh.setFormatter(fmt)
    root.addHandler(fh)
    root.addHandler(sh)
    root.addHandler(ring)
    logging.getLogger("uvicorn.access").setLevel(logging.WARNING)


class Events:
    """Operator-facing event timeline: persisted in SQLite, pushed over WebSocket, mirrored to the log."""

    def __init__(self, store: Store, hub: Hub) -> None:
        self.store = store
        self.hub = hub

    def add(self, severity: str, category: str, message: str, data: Any = None) -> dict:
        ev = self.store.add_event(severity, category, message, data, ts=time.time())
        level = {"error": logging.ERROR, "critical": logging.CRITICAL, "warning": logging.WARNING}.get(severity, logging.INFO)
        log.log(level, "[%s] %s", category, message)
        self.hub.publish("event", ev)
        return ev
