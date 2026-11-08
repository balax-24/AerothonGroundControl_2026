from __future__ import annotations

from collections import deque

from backend.app.contracts import MissionLogEntry, make_id, utc_now


class MissionLogService:
    def __init__(self, limit: int = 200) -> None:
        self.entries: deque[MissionLogEntry] = deque(maxlen=limit)

    def add(self, level: str, category: str, message: str, metadata: dict | None = None) -> MissionLogEntry:
        entry = MissionLogEntry(
            id=make_id("log"),
            timestamp=utc_now(),
            level=level,
            category=category,
            message=message,
            metadata=metadata or {},
        )
        self.entries.appendleft(entry)
        return entry

    def list(self) -> list[MissionLogEntry]:
        return list(self.entries)
