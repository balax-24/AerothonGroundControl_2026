from __future__ import annotations

import asyncio
from collections import defaultdict
from typing import Any


class EventBus:
    def __init__(self) -> None:
        self._topics: dict[str, set[asyncio.Queue[Any]]] = defaultdict(set)

    async def publish(self, topic: str, payload: Any) -> None:
        for queue in list(self._topics[topic]):
            await queue.put(payload)

    def subscribe(self, topic: str) -> asyncio.Queue[Any]:
        queue: asyncio.Queue[Any] = asyncio.Queue()
        self._topics[topic].add(queue)
        return queue

    def unsubscribe(self, topic: str, queue: asyncio.Queue[Any]) -> None:
        self._topics[topic].discard(queue)
