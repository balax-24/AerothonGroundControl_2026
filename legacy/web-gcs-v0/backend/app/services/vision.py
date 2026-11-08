from __future__ import annotations

import math
import time
from collections import deque

from backend.app.contracts import DetectionEvent, make_id, utc_now


class VisionService:
    def __init__(self, limit: int = 50) -> None:
        self._phase = 0.0
        self._last_tick = time.monotonic()
        self.detections: deque[DetectionEvent] = deque(maxlen=limit)
        self._seed()

    def _seed(self) -> None:
        self.detections.appendleft(
            DetectionEvent(
                id=make_id("det"),
                class_name="landing-marker",
                confidence=0.96,
                bbox={"x": 0.42, "y": 0.38, "w": 0.18, "h": 0.18},
                frame_time=utc_now(),
                stream_source="siyi-a8-mini",
                lat=13.0875,
                lon=80.2765,
            )
        )

    def list(self) -> list[DetectionEvent]:
        return list(self.detections)

    def tick(self) -> DetectionEvent:
        now = time.monotonic()
        delta = now - self._last_tick
        self._last_tick = now
        self._phase += delta
        event = DetectionEvent(
            id=make_id("det"),
            class_name="survivor-marker" if int(self._phase) % 2 == 0 else "supply-zone",
            confidence=0.82 + abs(math.sin(self._phase)) * 0.15,
            bbox={
                "x": 0.2 + abs(math.sin(self._phase * 0.9)) * 0.45,
                "y": 0.18 + abs(math.cos(self._phase * 0.7)) * 0.35,
                "w": 0.16,
                "h": 0.14,
            },
            frame_time=utc_now(),
            stream_source="siyi-a8-mini",
            lat=13.0873 + math.sin(self._phase * 0.5) * 0.0012,
            lon=80.2768 + math.cos(self._phase * 0.5) * 0.0012,
        )
        self.detections.appendleft(event)
        return event
