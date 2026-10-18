import { api, fmt, fmtTime, LiveData, useNow } from "../api";
import { useToast } from "./Confirm";

export const PAGES = ["Fly", "Plan", "Camera", "Preflight", "System", "Logs", "Settings"] as const;
export type Page = (typeof PAGES)[number];

export default function TopBar({ live, page, setPage }: { live: LiveData; page: Page; setPage: (p: Page) => void }) {
  const now = useNow(500);
  const toast = useToast();
  const st = live.status;
  const wsAge = live.lastMessage ? (now - live.lastMessage) / 1000 : null;
  const backendOk = live.ws === "open" && wsAge !== null && wsAge < 2.5;
  const v = st?.vehicle;
  const hbAge = st?.fresh.heartbeat_age ?? null;
  const linkState = !st ? "bad" : !st.link.connected ? "bad" : st.fresh.heartbeat_ok ? "ok" : "bad";
  const linkText = !st ? "MAVLink ?" : !st.link.connected ? "MAVLink: no link" : hbAge === null ? "MAVLink: no heartbeat" : st.fresh.heartbeat_ok ? `MAVLink ${hbAge.toFixed(1)}s` : `HEARTBEAT LOST ${hbAge.toFixed(0)}s`;
  const cam = st?.camera;
  const camText = !cam ? "Camera ?" : cam.mode === "off" ? "Camera off" : cam.mode === "external" ? "Camera external" : cam.video?.ok ? `Camera ${cam.video.frame_age?.toFixed(1)}s` : "Camera: no video";
  const camCls = !cam ? "bad" : cam.mode !== "builtin" ? "info" : cam.video?.ok ? "ok" : "bad";
  const clock = st?.clock;
  const clockCls = !clock ? "" : clock.remaining_s <= 0 ? "bad" : clock.remaining_s <= 120 ? "warn" : clock.running ? "ok" : "";
  const crit = st?.warnings.filter((w) => w.level === "critical") ?? [];
  const warn = st?.warnings.filter((w) => w.level !== "critical") ?? [];

  const clockAction = async (action: string) => {
    try { await api("/api/clock", { body: { action } }); } catch (e: any) { toast("err", e.message); }
  };

  return (
    <header className="topbar">
      <div className="row wrap gap">
        <span className={`source src-${st?.source ?? "UNKNOWN"}`} title="Where the data comes from">{st?.source ?? "NO DATA"}</span>
        <nav className="tabs">
          {PAGES.map((p) => <button key={p} className={p === page ? "on" : ""} onClick={() => setPage(p)}>{p}</button>)}
        </nav>
        <div className="row wrap gap status-pills">
          <span className={`pill ${backendOk ? "ok" : "bad"}`} title="Browser to backend WebSocket">
            {live.ws === "unauthorized" ? "Bad token" : backendOk ? "Backend" : live.ws === "open" ? `Backend stale ${wsAge?.toFixed(0)}s` : "Backend offline"}
          </span>
          <span className={`pill ${linkState}`} title={st?.link.port || st?.link.error}>{linkText}</span>
          <span className={`pill ${camCls}`} title={cam?.video?.error}>{camText}</span>
          {v && (
            <>
              <span className={`pill ${v.armed ? "armed" : "ok"}`}>{v.armed === null ? "—" : v.armed ? "ARMED" : "Disarmed"}</span>
              <span className="pill info">{v.mode ?? "—"}</span>
              <span className={`pill ${v.gps_fix !== null && v.gps_fix >= 3 ? "ok" : "bad"}`}>{v.gps_fix_name ?? "GPS ?"} {v.satellites ?? ""}</span>
              <span className={`pill ${v.battery_pct !== null && v.battery_pct < 30 ? "warn" : "ok"}`}>{fmt(v.battery_v, 2, "V")} {v.battery_pct !== null ? `${v.battery_pct}%` : ""}</span>
            </>
          )}
          {st?.recording && <span className="pill rec" title="Flight data recording">● REC #{st.recording}</span>}
        </div>
        <div className={`clock ${clockCls}`} title="Rulebook mission slot: 15 minutes from takeoff throttle-up">
          <span className="clock-time">{clock ? fmtTime(clock.remaining_s) : "--:--"}</span>
          <span className="clock-sub">{clock?.running ? "running" : "slot"} · {clock ? fmtTime(clock.elapsed_s) : ""}</span>
          <div className="clock-btns">
            {clock?.running ? <button onClick={() => clockAction("stop")}>Stop</button> : <button onClick={() => clockAction("start")}>Start</button>}
            <button onClick={() => clockAction("reset")}>Reset</button>
          </div>
        </div>
      </div>
      {(crit.length > 0 || warn.length > 0) && (
        <div className="warnings">
          {crit.map((w) => <span key={w.code} className="w crit">⚠ {w.message}</span>)}
          {warn.map((w) => <span key={w.code} className="w warn">{w.message}</span>)}
        </div>
      )}
    </header>
  );
}
