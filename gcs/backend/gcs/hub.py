"""Thread-safe fan-out from worker threads to asyncio WebSocket clients."""
from __future__ import annotations

import asyncio
import json
import time
from typing import Any


class Hub:
    def __init__(self) -> None:
        self.loop: asyncio.AbstractEventLoop | None = None
        self.queues: set[asyncio.Queue] = set()

    def attach(self, loop: asyncio.AbstractEventLoop) -> None:
        self.loop = loop

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=200)
        self.queues.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self.queues.discard(q)

    def publish(self, kind: str, payload: Any) -> None:
        if self.loop is None or self.loop.is_closed():
            return
        text = json.dumps({"type": kind, "ts": time.time(), "data": payload}, default=str)
        try:
            self.loop.call_soon_threadsafe(self._fan, text)
        except RuntimeError:
            pass

    def _fan(self, text: str) -> None:
        for q in list(self.queues):
            if q.full():
                try:
                    q.get_nowait()  # slow client: drop the oldest message, never block the link
                except asyncio.QueueEmpty:
                    pass
            q.put_nowait(text)
