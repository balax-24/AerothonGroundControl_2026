"""Vehicle operations through the single MAVLink owner: mission transfer, commands, parameters.

All transfers follow the documented MAVLink protocols (https://mavlink.io/en/services/mission.html,
parameter protocol) with acknowledgements, bounded retries, timeouts and cancellation. A transfer is
only reported as successful after the vehicle's final acknowledgement.
"""
from __future__ import annotations

import logging
import math
import queue
import threading
import time
from pathlib import Path
from typing import Any, Callable

from pymavlink import mavutil

from .applog import Events
from .hub import Hub
from .link import MavLink

log = logging.getLogger("gcs.ops")
mavlink = mavutil.mavlink

MISSION_TYPES = {"mission": 0, "fence": 1, "rally": 2}


def _enum_name(enum: str, value: int) -> str:
    try:
        return mavlink.enums[enum][value].name
    except Exception:
        return str(value)


class TransferError(Exception):
    pass


class Cancelled(Exception):
    pass


class MissionTransfer:
    STEP_TIMEOUT = 1.5
    MAX_RETRIES = 5

    def __init__(self, link: MavLink, events: Events, hub: Hub) -> None:
        self.link = link
        self.events = events
        self.hub = hub
        self.lock = threading.Lock()
        self.cancel_flag = threading.Event()
        self.status: dict[str, Any] = {"op": None, "state": "idle", "mission_type": None, "progress": 0,
                                       "total": 0, "message": "", "retries": 0, "started": None, "finished": None}
        self.last_result: dict[str, Any] = {}
        self.vehicle_copies: dict[str, list[dict]] = {}  # last confirmed upload/download per type
        # When/how each copy was confirmed by the vehicle (ack or full download), and on which link epoch.
        self.copies_info: dict[str, dict[str, Any]] = {}

    def _confirmed(self, mtype_name: str, items: list[dict], how: str) -> None:
        self.vehicle_copies[mtype_name] = items
        self.copies_info[mtype_name] = {"how": how, "at": time.time(), "count": len(items),
                                        "link_epoch": self.link.reconnects, "source": self.link.s.source_label}

    def copies_meta(self) -> dict[str, dict[str, Any]]:
        """For the UI: 'on vehicle' only means acknowledged by the vehicle. A copy confirmed before the
        link reconnected is flagged so the operator re-downloads it to verify."""
        return {k: v | {"current_link": v["link_epoch"] == self.link.reconnects} for k, v in self.copies_info.items()}

    def _set(self, **kw: Any) -> None:
        self.status.update(kw)
        self.hub.publish("transfer", dict(self.status))

    def busy(self) -> bool:
        return self.status["state"] == "running"

    def cancel(self) -> None:
        if self.busy():
            self.cancel_flag.set()

    def _begin(self, op: str, mtype: str, total: int) -> None:
        self.cancel_flag.clear()
        self._set(op=op, state="running", mission_type=mtype, progress=0, total=total, message="Starting",
                  retries=0, started=time.time(), finished=None)

    def _finish(self, state: str, message: str, data: Any = None) -> dict:
        self._set(state=state, message=message, finished=time.time())
        sev = {"success": "info", "cancelled": "warning"}.get(state, "error")
        self.events.add(sev, "mission", f"{self.status['op']} {self.status['mission_type']}: {message}")
        self.last_result = {"ok": state == "success", "state": state, "message": message, "data": data}
        return self.last_result

    def run_async(self, fn: Callable[[], dict]) -> None:
        threading.Thread(target=fn, daemon=True, name="mission-transfer").start()

    def _wait(self, q: queue.Queue, accept: Callable[[str, dict], bool], timeout: float) -> tuple[str, dict] | None:
        end = time.time() + timeout
        while time.time() < end:
            if self.cancel_flag.is_set():
                raise Cancelled()
            try:
                mtype, d, _s, _c = q.get(timeout=0.1)
            except queue.Empty:
                continue
            if accept(mtype, d):
                return mtype, d
        return None

    # ---------------------------------------------------------------- upload
    def upload(self, mtype_name: str, items: list[dict]) -> dict:
        if not self.lock.acquire(blocking=False):
            return {"ok": False, "state": "busy", "message": "Another transfer is running"}
        mtype = MISSION_TYPES[mtype_name]
        count = len(items)
        q = self.link.subscribe({"MISSION_REQUEST", "MISSION_REQUEST_INT", "MISSION_ACK"})
        try:
            self._begin("upload", mtype_name, count)
            sysid, compid = self.link.target
            send_count = lambda: self.link.send(lambda mav: mav.mission_count_send(sysid, compid, count, mtype))
            send_count()
            last_sent: Callable[[], None] = send_count
            requested: set[int] = set()
            retries = 0
            while True:
                got = self._wait(q, lambda t, d: d.get("mission_type", 0) == mtype, self.STEP_TIMEOUT)
                if got is None:
                    retries += 1
                    self._set(retries=self.status["retries"] + 1, message=f"Timeout, retry {retries}/{self.MAX_RETRIES}")
                    if retries > self.MAX_RETRIES:
                        raise TransferError("No response from vehicle (timeout after retries)")
                    last_sent()
                    continue
                t, d = got
                if t == "MISSION_ACK":
                    result = d["type"]
                    if result == mavlink.MAV_MISSION_ACCEPTED:
                        if count == 0 or len(requested) == count:
                            self._confirmed(mtype_name, items, "upload acknowledged")
                            return self._finish("success", f"Vehicle accepted {count} items")
                        raise TransferError(f"Vehicle sent ACCEPTED after only {len(requested)}/{count} items")
                    raise TransferError(f"Vehicle rejected: {_enum_name('MAV_MISSION_RESULT', result)}")
                seq = d["seq"]
                if seq >= count:
                    raise TransferError(f"Vehicle requested item {seq} of {count}")
                it = items[seq]

                def send_item(it: dict = it, seq: int = seq) -> None:
                    self.link.send(lambda mav: mav.mission_item_int_send(
                        sysid, compid, seq, it["frame"], it["command"], 1 if seq == 0 and mtype == 0 else 0,
                        it.get("autocontinue", 1), it["param1"], it["param2"], it["param3"], it["param4"],
                        it["x"], it["y"], it["z"], mtype))

                send_item()
                last_sent = send_item
                retries = 0
                requested.add(seq)
                self._set(progress=len(requested), message=f"Sent item {seq + 1}/{count}")
        except Cancelled:
            try:
                self.link.send(lambda mav: mav.mission_ack_send(*self.link.target, mavlink.MAV_MISSION_OPERATION_CANCELLED, mtype))
            except Exception:
                pass
            return self._finish("cancelled", "Upload cancelled by operator")
        except (TransferError, ConnectionError) as exc:
            return self._finish("failed", str(exc))
        finally:
            self.link.unsubscribe(q)
            self.lock.release()

    # ---------------------------------------------------------------- download
    def download(self, mtype_name: str) -> dict:
        if not self.lock.acquire(blocking=False):
            return {"ok": False, "state": "busy", "message": "Another transfer is running"}
        mtype = MISSION_TYPES[mtype_name]
        q = self.link.subscribe({"MISSION_COUNT", "MISSION_ITEM_INT", "MISSION_ITEM", "MISSION_ACK"})
        try:
            self._begin("download", mtype_name, 0)
            sysid, compid = self.link.target
            got = None
            for attempt in range(self.MAX_RETRIES + 1):
                self.link.send(lambda mav: mav.mission_request_list_send(sysid, compid, mtype))
                got = self._wait(q, lambda t, d: t == "MISSION_COUNT" and d.get("mission_type", 0) == mtype, self.STEP_TIMEOUT)
                if got:
                    break
                self._set(retries=attempt + 1, message=f"Waiting for count, retry {attempt + 1}")
            if not got:
                raise TransferError("Vehicle did not send MISSION_COUNT")
            count = got[1]["count"]
            self._set(total=count)
            items: list[dict] = []
            for seq in range(count):
                item = None
                for attempt in range(self.MAX_RETRIES + 1):
                    self.link.send(lambda mav, s=seq: mav.mission_request_int_send(sysid, compid, s, mtype))
                    item = self._wait(q, lambda t, d, s=seq: t in ("MISSION_ITEM_INT", "MISSION_ITEM") and d["seq"] == s
                                      and d.get("mission_type", 0) == mtype, self.STEP_TIMEOUT)
                    if item:
                        break
                    self._set(retries=self.status["retries"] + 1, message=f"Item {seq} timeout, retry {attempt + 1}")
                if not item:
                    raise TransferError(f"Item {seq} not received")
                t, d = item
                if t == "MISSION_ITEM":  # float lat/lon variant
                    d = dict(d, x=int(round(d["x"] * 1e7)), y=int(round(d["y"] * 1e7)))
                items.append({k: d[k] for k in ("command", "frame", "param1", "param2", "param3", "param4", "x", "y", "z", "autocontinue")})
                self._set(progress=seq + 1, message=f"Received item {seq + 1}/{count}")
            self.link.send(lambda mav: mav.mission_ack_send(sysid, compid, mavlink.MAV_MISSION_ACCEPTED, mtype))
            self._confirmed(mtype_name, items, "downloaded")
            return self._finish("success", f"Downloaded {count} items", items)
        except Cancelled:
            try:
                self.link.send(lambda mav: mav.mission_ack_send(*self.link.target, mavlink.MAV_MISSION_OPERATION_CANCELLED, mtype))
            except Exception:
                pass
            return self._finish("cancelled", "Download cancelled by operator")
        except (TransferError, ConnectionError) as exc:
            return self._finish("failed", str(exc))
        finally:
            self.link.unsubscribe(q)
            self.lock.release()

    # ---------------------------------------------------------------- clear
    def clear(self, mtype_name: str) -> dict:
        if not self.lock.acquire(blocking=False):
            return {"ok": False, "state": "busy", "message": "Another transfer is running"}
        mtype = MISSION_TYPES[mtype_name]
        q = self.link.subscribe({"MISSION_ACK"})
        try:
            self._begin("clear", mtype_name, 0)
            sysid, compid = self.link.target
            for attempt in range(self.MAX_RETRIES + 1):
                self.link.send(lambda mav: mav.mission_clear_all_send(sysid, compid, mtype))
                got = self._wait(q, lambda t, d: d.get("mission_type", 0) == mtype, self.STEP_TIMEOUT)
                if got:
                    if got[1]["type"] == mavlink.MAV_MISSION_ACCEPTED:
                        self._confirmed(mtype_name, [], "cleared (acknowledged)")
                        return self._finish("success", "Cleared on vehicle")
                    raise TransferError(f"Vehicle rejected clear: {_enum_name('MAV_MISSION_RESULT', got[1]['type'])}")
            raise TransferError("No acknowledgement for clear")
        except Cancelled:
            return self._finish("cancelled", "Clear cancelled")
        except (TransferError, ConnectionError) as exc:
            return self._finish("failed", str(exc))
        finally:
            self.link.unsubscribe(q)
            self.lock.release()


# =====================================================================================
class Commands:
    """Operator commands. Each is explicit, allow-listed, needs confirm=true at the API,
    and reports the vehicle's COMMAND_ACK result instead of assuming success."""

    def __init__(self, link: MavLink, events: Events) -> None:
        self.link = link
        self.events = events
        self.lock = threading.Lock()

    def command_long(self, command: int, params: list[float], label: str, timeout: float = 1.5, retries: int = 3) -> dict:
        p = (list(params) + [0] * 7)[:7]
        q = self.link.subscribe({"COMMAND_ACK"})
        try:
            sysid, compid = self.link.target
            for attempt in range(retries):
                self.link.send(lambda mav, a=attempt: mav.command_long_send(sysid, compid, command, a, *p))
                end = time.time() + timeout
                while time.time() < end:
                    try:
                        _t, d, _s, _c = q.get(timeout=0.1)
                    except queue.Empty:
                        continue
                    if d["command"] != command:
                        continue
                    result = d["result"]
                    name = _enum_name("MAV_RESULT", result)
                    if result == mavlink.MAV_RESULT_IN_PROGRESS:
                        end = time.time() + timeout
                        continue
                    ok = result == mavlink.MAV_RESULT_ACCEPTED
                    self.events.add("info" if ok else "error", "command", f"{label}: {name}")
                    return {"ok": ok, "result": name, "attempts": attempt + 1}
            self.events.add("error", "command", f"{label}: no COMMAND_ACK after {retries} attempts")
            return {"ok": False, "result": "NO_ACK", "attempts": retries}
        except ConnectionError as exc:
            return {"ok": False, "result": "NO_LINK", "message": str(exc)}
        finally:
            self.link.unsubscribe(q)

    def mode_names(self) -> list[str]:
        vt = self.link.snapshot()["vehicle"]["vehicle_type"]
        mapping = mavutil.mode_mapping_byname(vt if vt is not None else 2) or {}
        return sorted(mapping.keys())

    def set_mode(self, name: str) -> dict:
        vt = self.link.snapshot()["vehicle"]["vehicle_type"]
        mapping = mavutil.mode_mapping_byname(vt if vt is not None else 2) or {}
        if name not in mapping:
            return {"ok": False, "result": "UNKNOWN_MODE", "message": f"Mode {name} not available for this vehicle"}
        return self.command_long(mavlink.MAV_CMD_DO_SET_MODE,
                                 [mavlink.MAV_MODE_FLAG_CUSTOM_MODE_ENABLED, mapping[name]], f"Set mode {name}")

    def arm(self, arm: bool) -> dict:
        # Never uses the force-arm/disarm magic number: ArduPilot pre-arm checks stay in charge.
        return self.command_long(mavlink.MAV_CMD_COMPONENT_ARM_DISARM, [1 if arm else 0], "Arm" if arm else "Disarm")

    def takeoff(self, alt: float) -> dict:
        return self.command_long(mavlink.MAV_CMD_NAV_TAKEOFF, [0, 0, 0, math.nan, 0, 0, alt], f"Takeoff to {alt} m")

    def mission_start(self) -> dict:
        return self.command_long(mavlink.MAV_CMD_MISSION_START, [0, 0], "Mission start")

    def set_current(self, seq: int) -> dict:
        return self.command_long(mavlink.MAV_CMD_DO_SET_MISSION_CURRENT, [seq], f"Set current waypoint {seq}")

    def servo(self, servo: int, pwm: int) -> dict:
        return self.command_long(mavlink.MAV_CMD_DO_SET_SERVO, [servo, pwm], f"Servo {servo} -> {pwm}")

    def gripper(self, release: bool) -> dict:
        return self.command_long(mavlink.MAV_CMD_DO_GRIPPER, [1, 0 if release else 1], "Gripper release" if release else "Gripper grab")

    def reboot_autopilot(self) -> dict:
        return self.command_long(mavlink.MAV_CMD_PREFLIGHT_REBOOT_SHUTDOWN, [1], "Reboot autopilot", retries=1)


# =====================================================================================
FAILSAFE_DOC = {
    "BATT_FS_LOW_ACT": {0: "None", 1: "Land", 2: "RTL", 3: "SmartRTL or RTL", 4: "SmartRTL or Land", 5: "Terminate",
                        6: "Auto DO_LAND_START or RTL", 7: "Brake or Land"},
    "FS_GCS_ENABLE": {0: "Disabled", 1: "RTL", 2: "Continue mission in Auto (deprecated)", 3: "SmartRTL or RTL",
                      4: "SmartRTL or Land", 5: "Land", 6: "Auto DO_LAND_START or RTL", 7: "Brake or Land"},
    "FS_THR_ENABLE": {0: "Disabled", 1: "RTL", 2: "Continue mission in Auto", 3: "Land", 4: "SmartRTL or RTL",
                      5: "SmartRTL or Land", 6: "Auto DO_LAND_START or RTL", 7: "Brake or Land"},
    "FENCE_ACTION": {0: "Report only", 1: "RTL or Land", 2: "Always Land", 3: "SmartRTL or RTL or Land",
                     4: "Brake or Land", 5: "SmartRTL or Land"},
}
RTL_LIKE = {"BATT_FS_LOW_ACT": {2, 3, 6}, "FS_GCS_ENABLE": {1, 3, 6}, "FS_THR_ENABLE": {1, 4, 6}}


def failsafe_checklist(params: dict[str, float], fence_on_vehicle: bool | None) -> list[dict]:
    """Read-only evaluation of the rulebook 5.4 item 6 checks (RTL on low battery, RTL on datalink
    loss, geofence). Parameter names are ArduCopter 4.x; missing names are reported, never guessed."""
    out: list[dict] = []

    def get(name: str) -> float | None:
        return params.get(name)

    def item(key: str, title: str, status: str, detail: str) -> None:
        out.append({"key": key, "title": title, "status": status, "detail": detail})

    act, volt, mah = get("BATT_FS_LOW_ACT"), get("BATT_LOW_VOLT"), get("BATT_LOW_MAH")
    if act is None:
        item("batt", "RTL on low battery", "unknown", "BATT_FS_LOW_ACT not found (fetch parameters)")
    else:
        desc = FAILSAFE_DOC["BATT_FS_LOW_ACT"].get(int(act), str(act))
        trig = []
        if volt:
            trig.append(f"BATT_LOW_VOLT={volt}")
        if mah:
            trig.append(f"BATT_LOW_MAH={mah}")
        if int(act) in RTL_LIKE["BATT_FS_LOW_ACT"] and trig:
            item("batt", "RTL on low battery", "pass", f"Action {desc}; trigger {', '.join(trig)}")
        elif int(act) in RTL_LIKE["BATT_FS_LOW_ACT"]:
            item("batt", "RTL on low battery", "warn", f"Action {desc} but BATT_LOW_VOLT/BATT_LOW_MAH are 0 (never triggers)")
        else:
            item("batt", "RTL on low battery", "fail", f"Action is {desc}, not RTL")

    gcs, thr = get("FS_GCS_ENABLE"), get("FS_THR_ENABLE")
    if gcs is None and thr is None:
        item("link", "RTL on datalink loss", "unknown", "FS_GCS_ENABLE / FS_THR_ENABLE not found")
    else:
        parts = []
        ok = False
        if gcs is not None:
            parts.append(f"GCS link: {FAILSAFE_DOC['FS_GCS_ENABLE'].get(int(gcs), gcs)}")
            ok = ok or int(gcs) in RTL_LIKE["FS_GCS_ENABLE"]
        if thr is not None:
            parts.append(f"RC link: {FAILSAFE_DOC['FS_THR_ENABLE'].get(int(thr), thr)}")
            ok = ok or int(thr) in RTL_LIKE["FS_THR_ENABLE"]
        both = (gcs is not None and int(gcs) in RTL_LIKE["FS_GCS_ENABLE"]) and (thr is not None and int(thr) in RTL_LIKE["FS_THR_ENABLE"])
        item("link", "RTL on datalink loss", "pass" if both else ("warn" if ok else "fail"), "; ".join(parts))

    en, ftype, fact = get("FENCE_ENABLE"), get("FENCE_TYPE"), get("FENCE_ACTION")
    if en is None:
        item("fence", "Geofence configured", "unknown", "FENCE_ENABLE not found")
    else:
        bits = int(ftype or 0)
        kinds = [n for b, n in ((1, "max alt"), (2, "circle"), (4, "polygon"), (8, "min alt")) if bits & b]
        detail = f"FENCE_ENABLE={int(en)}, types: {', '.join(kinds) or 'none'}, action: {FAILSAFE_DOC['FENCE_ACTION'].get(int(fact or 0), fact)}"
        if get("FENCE_ALT_MAX") is not None:
            detail += f", alt max {get('FENCE_ALT_MAX')} m"
        if fence_on_vehicle is not None:
            detail += "; polygon fence on vehicle" if fence_on_vehicle else "; no polygon fence on vehicle"
        good = int(en) == 1 and bits & 4 and int(fact or 0) != 0 and fence_on_vehicle is not False
        item("fence", "Geofence configured", "pass" if good else ("warn" if int(en) == 1 else "fail"), detail)

    rtl_alt = get("RTL_ALT")
    if rtl_alt is not None:
        item("rtl_alt", "RTL altitude", "info", f"RTL_ALT={rtl_alt / 100:.1f} m (check it clears obstacles and the corridor)")
    arming = get("ARMING_CHECK")
    if arming is not None:
        item("arming", "Pre-arm checks", "pass" if int(arming) != 0 else "fail", f"ARMING_CHECK={int(arming)}")
    ekf = get("FS_EKF_ACTION")
    if ekf is not None:
        item("ekf", "EKF failsafe", "pass" if int(ekf) != 0 else "warn", f"FS_EKF_ACTION={int(ekf)}")
    return out


class Params:
    def __init__(self, link: MavLink, events: Events, hub: Hub, backup_dir: Path) -> None:
        self.link = link
        self.events = events
        self.hub = hub
        self.backup_dir = backup_dir
        self.values: dict[str, dict] = {}
        self.total = 0
        self.lock = threading.Lock()
        self.status = {"state": "idle", "received": 0, "total": 0, "message": "", "fetched_at": None, "backup": None}
        link.add_listener(self._on_message)

    def _on_message(self, mtype: str, d: dict, _s: int, _c: int) -> None:
        if mtype != "PARAM_VALUE":
            return
        name = d["param_id"]
        if isinstance(name, bytes):
            name = name.decode(errors="replace")
        name = name.rstrip("\x00")
        self.values[name] = {"value": d["param_value"], "type": d["param_type"], "index": d["param_index"]}
        self.total = d["param_count"]

    def _set(self, **kw: Any) -> None:
        self.status.update(kw)
        self.hub.publish("params", dict(self.status))

    def fetch_all(self) -> dict:
        if not self.lock.acquire(blocking=False):
            return {"ok": False, "message": "Parameter fetch already running"}
        try:
            self.values.clear()
            self.total = 0
            self._set(state="running", received=0, total=0, message="Requesting parameter list")
            sysid, compid = self.link.target
            self.link.send(lambda mav: mav.param_request_list_send(sysid, compid))
            last_count, idle_since = -1, time.time()
            while time.time() - idle_since < 3:
                time.sleep(0.2)
                n = len(self.values)
                if n != last_count:
                    last_count, idle_since = n, time.time()
                    self._set(received=n, total=self.total)
                if self.total and n >= self.total:
                    break
            for _pass in range(3):
                if not self.total or len(self.values) >= self.total:
                    break
                have = {v["index"] for v in self.values.values()}
                missing = [i for i in range(self.total) if i not in have]
                self._set(message=f"Re-requesting {len(missing)} missing parameters")
                for idx in missing:
                    self.link.send(lambda mav, i=idx: mav.param_request_read_send(sysid, compid, b"", i))
                    time.sleep(0.02)
                time.sleep(1.5)
            n = len(self.values)
            if n == 0:
                self._set(state="failed", message="No parameters received")
                return {"ok": False, "message": "No parameters received"}
            backup = self.save_backup("fetch")
            complete = self.total and n >= self.total
            msg = f"Received {n}/{self.total} parameters" + ("" if complete else " (incomplete)")
            self._set(state="success" if complete else "partial", received=n, total=self.total, message=msg,
                      fetched_at=time.time(), backup=backup.name)
            self.events.add("info" if complete else "warning", "params", msg + f"; backup {backup.name}")
            return {"ok": True, "message": msg}
        except ConnectionError as exc:
            self._set(state="failed", message=str(exc))
            return {"ok": False, "message": str(exc)}
        finally:
            self.lock.release()

    def flat(self) -> dict[str, float]:
        return {k: v["value"] for k, v in self.values.items()}

    def save_backup(self, reason: str) -> Path:
        path = self.backup_dir / f"params-{time.strftime('%Y%m%d-%H%M%S')}-{reason}.param"
        lines = [f"# AeroTHON GCS parameter backup ({reason}) {time.ctime()}"]
        lines += [f"{k},{v['value']:.7g}" for k, v in sorted(self.values.items())]
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return path

    def set_param(self, name: str, value: float) -> dict:
        """Change one parameter. The old value is recorded and backed up first; the new value is only
        reported as applied when the vehicle echoes it back in PARAM_VALUE."""
        if name not in self.values:
            return {"ok": False, "message": f"{name} is not in the fetched parameter list. Fetch parameters first."}
        if not math.isfinite(value):
            return {"ok": False, "message": "Value must be a finite number"}
        old = self.values[name]
        backup = self.save_backup(f"before-{name}")
        q = self.link.subscribe({"PARAM_VALUE"})
        try:
            sysid, compid = self.link.target
            for attempt in range(3):
                self.link.send(lambda mav: mav.param_set_send(sysid, compid, name.encode(), float(value), old["type"]))
                end = time.time() + 2
                while time.time() < end:
                    try:
                        _t, d, _s, _c = q.get(timeout=0.1)
                    except queue.Empty:
                        continue
                    pid = d["param_id"]
                    pid = (pid.decode() if isinstance(pid, bytes) else pid).rstrip("\x00")
                    if pid == name:
                        applied = d["param_value"]
                        ok = math.isclose(applied, value, rel_tol=1e-5, abs_tol=1e-6)
                        self.events.add("warning" if ok else "error", "params",
                                        f"PARAM {name}: {old['value']:.7g} -> {applied:.7g}" + ("" if ok else f" (requested {value})"),
                                        {"old": old["value"], "new": applied, "backup": backup.name})
                        return {"ok": ok, "old": old["value"], "value": applied, "backup": backup.name}
            self.events.add("error", "params", f"PARAM {name}: no confirmation from vehicle")
            return {"ok": False, "message": "No PARAM_VALUE confirmation from vehicle", "backup": backup.name}
        except ConnectionError as exc:
            return {"ok": False, "message": str(exc)}
        finally:
            self.link.unsubscribe(q)
