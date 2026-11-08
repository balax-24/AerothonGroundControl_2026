from __future__ import annotations

import json
import re

from backend.app.contracts import QrScanEvent, make_id, utc_now

NUMBER = r"-?\d{1,3}(?:\.\d+)?"
LABELED_PATTERN = re.compile(
    rf"(?:lat|latitude)\s*[:=]\s*(?P<lat>{NUMBER}).*?(?:lon|lng|longitude)\s*[:=]\s*(?P<lon>{NUMBER})",
    re.IGNORECASE,
)
TARGET_PATTERN = re.compile(
    rf"(?:target|coords?|location)\s*[:=]\s*(?P<lat>{NUMBER})\s*[,;/\s]\s*(?P<lon>{NUMBER})",
    re.IGNORECASE,
)
GEO_PATTERN = re.compile(
    rf"geo:\s*(?P<lat>{NUMBER})\s*,\s*(?P<lon>{NUMBER})",
    re.IGNORECASE,
)
QUERY_PATTERN = re.compile(
    rf"(?:[?&](?:q|query|ll|target)=|/search/)(?P<lat>{NUMBER})\s*,\s*(?P<lon>{NUMBER})",
    re.IGNORECASE,
)
PLAIN_PATTERN = re.compile(
    rf"(?<!\d)(?P<lat>-?\d{{1,2}}(?:\.\d+)?)\s*[,;/\s]\s*(?P<lon>-?\d{{1,3}}(?:\.\d+)?)(?!\d)"
)


class QrService:
    @staticmethod
    def _valid(lat: float, lon: float) -> bool:
        return -90 <= lat <= 90 and -180 <= lon <= 180

    def _parse_json(self, raw_value: str) -> tuple[float | None, float | None]:
        try:
            payload = json.loads(raw_value)
        except json.JSONDecodeError:
            return None, None

        if not isinstance(payload, dict):
            return None, None

        lat = payload.get("lat", payload.get("latitude"))
        lon = payload.get("lon", payload.get("lng", payload.get("longitude")))
        if lat is None or lon is None:
            target = payload.get("target")
            if isinstance(target, dict):
                lat = target.get("lat", target.get("latitude"))
                lon = target.get("lon", target.get("lng", target.get("longitude")))

        try:
            lat_f = float(lat)
            lon_f = float(lon)
        except (TypeError, ValueError):
            return None, None

        return (lat_f, lon_f) if self._valid(lat_f, lon_f) else (None, None)

    def _parse_regex(self, raw_value: str) -> tuple[float | None, float | None]:
        for pattern in (LABELED_PATTERN, TARGET_PATTERN, GEO_PATTERN, QUERY_PATTERN, PLAIN_PATTERN):
            match = pattern.search(raw_value)
            if not match:
                continue

            lat = float(match.group("lat"))
            lon = float(match.group("lon"))
            if self._valid(lat, lon):
                return lat, lon

        return None, None

    def parse(self, raw_value: str, source_frame_id: str = "frame_unknown", confidence: float = 0.9) -> QrScanEvent:
        lat, lon = self._parse_json(raw_value)
        if lat is None or lon is None:
            lat, lon = self._parse_regex(raw_value)

        return QrScanEvent(
            id=make_id("qr"),
            raw_value=raw_value,
            parsed_lat=lat,
            parsed_lon=lon,
            timestamp=utc_now(),
            confidence=confidence,
            source_frame_id=source_frame_id,
        )
