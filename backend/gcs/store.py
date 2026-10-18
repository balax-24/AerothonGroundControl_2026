"""SQLite persistence: event timeline, settings, flight recordings, QR / observation log."""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    severity TEXT NOT NULL,
    category TEXT NOT NULL,
    message TEXT NOT NULL,
    data TEXT
);
CREATE INDEX IF NOT EXISTS events_ts ON events(ts);
CREATE TABLE IF NOT EXISTS kv (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS flights (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started REAL NOT NULL,
    ended REAL,
    source TEXT NOT NULL,
    note TEXT
);
CREATE TABLE IF NOT EXISTS samples (
    flight_id INTEGER NOT NULL,
    ts REAL NOT NULL,
    lat REAL, lon REAL, alt_rel REAL, alt_msl REAL,
    groundspeed REAL, heading REAL, roll REAL, pitch REAL, yaw REAL,
    climb REAL, battery_v REAL, battery_a REAL, battery_pct REAL,
    mode TEXT, armed INTEGER, gps_fix INTEGER, satellites INTEGER, wp_seq INTEGER
);
CREATE INDEX IF NOT EXISTS samples_flight ON samples(flight_id, ts);
CREATE TABLE IF NOT EXISTS detections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    kind TEXT NOT NULL,
    value TEXT NOT NULL,
    lat REAL, lon REAL, alt_rel REAL,
    note TEXT,
    snapshot TEXT
);
"""

SAMPLE_COLUMNS = ["lat", "lon", "alt_rel", "alt_msl", "groundspeed", "heading", "roll", "pitch", "yaw",
                  "climb", "battery_v", "battery_a", "battery_pct", "mode", "armed", "gps_fix",
                  "satellites", "wp_seq"]


class Store:
    def __init__(self, path: Path | str):
        self.path = str(path)
        self.lock = threading.Lock()
        self.conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript(SCHEMA)

    def close(self) -> None:
        with self.lock:
            self.conn.close()

    # -- events -------------------------------------------------------------
    def add_event(self, severity: str, category: str, message: str, data: Any = None, ts: float | None = None) -> dict:
        ts = ts or time.time()
        with self.lock:
            cur = self.conn.execute(
                "INSERT INTO events(ts, severity, category, message, data) VALUES (?,?,?,?,?)",
                (ts, severity, category, message, json.dumps(data) if data is not None else None))
            event_id = cur.lastrowid
        return {"id": event_id, "ts": ts, "severity": severity, "category": category, "message": message, "data": data}

    def events(self, limit: int = 200, since_id: int = 0, category: str | None = None) -> list[dict]:
        sql = "SELECT * FROM events WHERE id > ?"
        args: list[Any] = [since_id]
        if category:
            sql += " AND category = ?"
            args.append(category)
        sql += " ORDER BY id DESC LIMIT ?"
        args.append(limit)
        with self.lock:
            rows = self.conn.execute(sql, args).fetchall()
        out = []
        for r in reversed(rows):
            d = dict(r)
            d["data"] = json.loads(d["data"]) if d["data"] else None
            out.append(d)
        return out

    # -- key/value settings -------------------------------------------------
    def get_kv(self, key: str, default: Any = None) -> Any:
        with self.lock:
            row = self.conn.execute("SELECT value FROM kv WHERE key = ?", (key,)).fetchone()
        return json.loads(row["value"]) if row else default

    def set_kv(self, key: str, value: Any) -> None:
        with self.lock:
            self.conn.execute("INSERT INTO kv(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                              (key, json.dumps(value)))

    # -- flight recording ---------------------------------------------------
    def start_flight(self, source: str, note: str = "") -> int:
        with self.lock:
            cur = self.conn.execute("INSERT INTO flights(started, source, note) VALUES (?,?,?)", (time.time(), source, note))
            return int(cur.lastrowid)

    def end_flight(self, flight_id: int) -> None:
        with self.lock:
            self.conn.execute("UPDATE flights SET ended = ? WHERE id = ? AND ended IS NULL", (time.time(), flight_id))

    def add_sample(self, flight_id: int, ts: float, values: dict) -> None:
        cols = ", ".join(SAMPLE_COLUMNS)
        marks = ", ".join("?" for _ in SAMPLE_COLUMNS)
        with self.lock:
            self.conn.execute(f"INSERT INTO samples(flight_id, ts, {cols}) VALUES (?, ?, {marks})",
                              [flight_id, ts] + [values.get(c) for c in SAMPLE_COLUMNS])

    def flights(self) -> list[dict]:
        with self.lock:
            rows = self.conn.execute(
                "SELECT f.*, (SELECT COUNT(*) FROM samples s WHERE s.flight_id = f.id) AS samples "
                "FROM flights f ORDER BY f.id DESC LIMIT 200").fetchall()
        return [dict(r) for r in rows]

    def samples(self, flight_id: int) -> list[dict]:
        with self.lock:
            rows = self.conn.execute("SELECT * FROM samples WHERE flight_id = ? ORDER BY ts", (flight_id,)).fetchall()
        return [dict(r) for r in rows]

    # -- detections / observations -----------------------------------------
    def add_detection(self, kind: str, value: str, lat=None, lon=None, alt_rel=None, note: str = "", snapshot: str = "") -> dict:
        ts = time.time()
        with self.lock:
            cur = self.conn.execute(
                "INSERT INTO detections(ts, kind, value, lat, lon, alt_rel, note, snapshot) VALUES (?,?,?,?,?,?,?,?)",
                (ts, kind, value, lat, lon, alt_rel, note, snapshot))
        return {"id": cur.lastrowid, "ts": ts, "kind": kind, "value": value, "lat": lat, "lon": lon,
                "alt_rel": alt_rel, "note": note, "snapshot": snapshot}

    def detections(self, limit: int = 500) -> list[dict]:
        with self.lock:
            rows = self.conn.execute("SELECT * FROM detections ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

    def clear_detections(self) -> None:
        with self.lock:
            self.conn.execute("DELETE FROM detections")
