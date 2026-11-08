import { useEffect, useMemo, useRef, useState } from "react";
import { api, ApiError, LiveData, useNow, WS_STALE_MS } from "../api";
import { NoticeAction, useNotify, Severity } from "../notify";
import type { Config, ConnState, Subsystem } from "../types";
import { useConfirm } from "./Confirm";
import { getVision, retryPersonModel, subscribeVision, VisionState } from "./vision";

export const OK_STATES: ConnState[] = ["CONNECTED", "SIMULATED", "DEGRADED"];
const SHORT: Record<string, string> = { backend: "Backend", pi_ssh: "Pi", pi_service: "Pi GCS", mavlink: "MAVLink", camera: "Camera", tiles: "Map", vision: "Vision" };

export const ago = (t: number | null | undefined, now = Date.now()) => {
  if (!t) return "never";
  const s = Math.max(0, (now - t) / 1000);
  if (s < 2) return "just now";
  if (s < 90) return `${s.toFixed(0)} s ago`;
  if (s < 5400) return `${(s / 60).toFixed(0)} min ago`;
  return new Date(t).toLocaleTimeString();
};

function backendSubsystem(live: LiveData, now: number): Subsystem {
  const role = live.status?.role;
  const fresh = live.ws === "open" && now - live.lastMessage < WS_STALE_MS;
  const nextIn = live.info.nextRetryAt ? Math.max(0, (live.info.nextRetryAt - now) / 1000) : null;
  let state: ConnState = "CONNECTING";
  let detail = `Connecting to ${location.host}…`;
  let category = "";
  if (live.ws === "unauthorized") { state = "ERROR"; detail = "The backend rejected this page's token"; category = "auth"; }
  else if (fresh) { state = "CONNECTED"; detail = `Live data from ${location.host}`; }
  else if (live.ws === "open" || live.ws === "stale") { state = "DEGRADED"; detail = `No data for ${((now - live.lastMessage) / 1000).toFixed(0)} s, reconnecting`; category = "stale"; }
  else if (live.ws === "retrying") {
    state = nextIn !== null && nextIn > 0.3 ? "DISCONNECTED" : "RETRYING";
    detail = `Cannot reach ${location.host}${live.info.lastError ? ` (${live.info.lastError})` : ""}`;
    category = "unreachable";
  }
  const laptop = role === "laptop";
  return {
    name: "backend", label: laptop ? "Laptop GCS backend" : role === "pi" ? "GCS backend on the Pi" : "GCS backend",
    state, detail, category, enabled: true, actionable: true, kind: "browser", local: true,
    causes: laptop
      ? ["The laptop GCS window was closed. Start it again with scripts\\Run-GCS-Laptop.cmd", "The backend crashed: check the window for errors"]
      : ["The Pi lost power or Wi-Fi", "The aerothon-gcs service is restarting or stopped", "This laptop left the Wi-Fi (TP-Link_4530)"],
    info: { host: location.host, next_retry_in: nextIn },
    last_ok: live.info.lastOpen && fresh ? now : live.lastMessage || null, last_data: live.lastMessage || null,
    last_attempt: null, last_change: 0, attempts: live.info.attempts, failures: live.info.failures,
    retrying: state === "RETRYING", next_retry_in: nextIn !== null ? Math.round(nextIn * 10) / 10 : null,
  };
}

function visionSubsystem(v: VisionState): Subsystem {
  return {
    name: "vision", label: "Person detector (browser)", state: v.state, detail: v.detail, category: v.state === "ERROR" ? "load_failed" : "",
    causes: ["No internet on this laptop (the TF.js model loads from a CDN)", "The browser blocked the CDN scripts"],
    info: {}, enabled: v.requested, actionable: v.requested, kind: "browser", local: true,
    last_ok: v.lastOk, last_data: null, last_attempt: null, last_change: 0, attempts: v.attempts, failures: v.failures,
    retrying: v.state === "RETRYING" || v.state === "CONNECTING", next_retry_in: null,
  };
}

export function useVisionState(): VisionState {
  const [v, setV] = useState(getVision());
  useEffect(() => subscribeVision(setV), []);
  return v;
}

/** All subsystems: two measured by the browser, the rest reported by the backend. */
export function useSubsystems(live: LiveData): Subsystem[] {
  const now = useNow(1000);
  const vision = useVisionState();
  return useMemo(() => {
    const backend = backendSubsystem(live, now);
    const backendOk = backend.state === "CONNECTED";
    const server = (live.status?.connections ?? []).map((s) => (backendOk ? s : { ...s, stale: true }));
    return [backend, ...server, visionSubsystem(vision)];
  }, [live, now, vision]);
}

export interface RetryResult { ok: boolean; message: string; state?: string }

/** One real, bounded attempt for a subsystem. Never sends a vehicle command. */
export async function retrySubsystem(name: string, live: LiveData): Promise<RetryResult> {
  if (name === "backend") {
    const ok = await live.reconnectNow();
    return { ok, message: ok ? `Connected to ${location.host}` : `Still cannot reach ${location.host}` };
  }
  if (name === "vision") {
    const ok = await retryPersonModel();
    return { ok, message: getVision().detail };
  }
  if (name === "tiles") window.dispatchEvent(new Event("gcs:tiles-retry"));
  try {
    const r = await api<{ ok: boolean; message: string; state: string }>(`/api/connections/${name}/retry`, { body: {}, timeoutMs: 40000 });
    return { ok: r.ok, message: r.message, state: r.state };
  } catch (e: any) {
    if (e instanceof ApiError && e.status === 0) return { ok: false, message: "The GCS backend is unreachable. Retry the backend connection first." };
    return { ok: false, message: e?.message ?? String(e) };
  }
}

/** Commands only when this page has fresh data AND the vehicle heartbeat is current. */
export function commandReadiness(live: LiveData, subs: Subsystem[]): { ok: boolean; reason: string } {
  const backend = subs.find((s) => s.name === "backend");
  const mav = subs.find((s) => s.name === "mavlink");
  const st = live.status;
  if (!backend || backend.state !== "CONNECTED") return { ok: false, reason: "No current data from the GCS backend: vehicle commands are disabled." };
  if (!st || st.source === "OFFLINE") return { ok: false, reason: "OFFLINE mode: there is no flight controller connected to this GCS." };
  if (!mav || mav.stale || !st.fresh.heartbeat_ok) return { ok: false, reason: "No current vehicle heartbeat: commands unavailable." };
  const want: ConnState[] = st.source === "SIMULATED" ? ["SIMULATED"] : ["CONNECTED", "DEGRADED"];
  if (!want.includes(mav.state)) return { ok: false, reason: `Flight controller link is ${mav.state}: commands unavailable.` };
  return { ok: true, reason: "" };
}

// ---------------------------------------------------------------------------------- notifications
interface Episode { key: string; since: number; notified: boolean; fails: number }

const failCount = (s: Subsystem) => (s.kind === "observed" ? Number(s.info?.attempts ?? s.failures) : s.failures);

function classify(s: Subsystem): "ok" | "fail" | "warn" | "pending" {
  if (s.state === "CONNECTED" || s.state === "SIMULATED") return "ok";
  if (s.state === "DEGRADED") return "warn";
  if (s.state === "DISCONNECTED" || s.state === "ERROR") return "fail";
  return "pending"; // CONNECTING / RETRYING: keep whatever episode is open
}

function describe(s: Subsystem, piHost: string): { title: string; message: string; dialog: string; severity: Severity; dialogWorthy: boolean } {
  const d = s.detail;
  switch (s.name) {
    case "backend":
      return { title: "GCS backend unreachable", severity: "error", dialogWorthy: true,
        message: `${d}. This page stays open and mission drafts are kept in this browser.`,
        dialog: `Lost the connection to the GCS backend at ${location.host}. The interface stays available with the last known data marked stale; it reconnects automatically.` };
    case "pi_ssh":
      return { title: "Raspberry Pi unavailable", severity: "error", dialogWorthy: true,
        message: `${piHost} could not be reached. Your dashboard remains available.`,
        dialog: `Could not reach ${piHost}. The GCS will remain available in offline mode. ${d}` };
    case "pi_service":
      return { title: "Pi GCS service not answering", severity: "error", dialogWorthy: true,
        message: `${d}. The laptop GCS keeps working.`, dialog: `${d}. Planning, saved missions and logs on this laptop keep working.` };
    case "mavlink":
      return { title: s.category === "heartbeat_lost" ? "Flight controller link lost" : s.state === "DEGRADED" ? "Flight controller link degraded" : "No flight controller connection",
        severity: s.state === "DEGRADED" ? "warning" : "error", dialogWorthy: s.state !== "DEGRADED",
        message: `${d}. Vehicle commands are disabled until the heartbeat returns.`,
        dialog: `${d}. Camera, map and mission editor keep working. Vehicle commands are disabled until a current heartbeat returns.` };
    case "camera":
      return { title: s.state === "DEGRADED" ? "Camera video stalled" : "Camera video unavailable", severity: s.state === "DEGRADED" ? "warning" : "error",
        dialogWorthy: s.state !== "DEGRADED", message: `${d}. Telemetry, map and planning keep working.`,
        dialog: `${d}. Telemetry, map and mission planning keep working without video.` };
    case "tiles":
      return { title: "Map tiles unavailable", severity: "warning", dialogWorthy: false,
        message: `${d}. Telemetry and planning are unaffected.`, dialog: "" };
    case "vision":
      return { title: "Person detector unavailable", severity: "warning", dialogWorthy: false,
        message: `${d}`, dialog: "" };
    default:
      return { title: `${s.label}: ${s.state}`, severity: "warning", dialogWorthy: false, message: d, dialog: "" };
  }
}

/**
 * Watches every subsystem and raises one notice (toast, plus a dialog for important ones)
 * per failure episode. Repeats update the same notice; recovery replaces it with a success toast.
 */
export function ConnectionWatcher({ live, config, goSettings }: { live: LiveData; config: Config | null; goSettings: () => void }) {
  const subs = useSubsystems(live);
  const n = useNotify();
  const confirm = useConfirm();
  const eps = useRef(new Map<string, Episode>());
  // result of the operator's last Retry, kept visible while automatic attempts continue
  const manual = useRef(new Map<string, { msg: string; until: number }>());
  const liveRef = useRef(live);
  liveRef.current = live;
  const cfgRef = useRef(config);
  cfgRef.current = config;
  const piHost = live.status ? (config?.connection?.pi_host || "the Pi") : "the Pi";

  const useSimulator = async () => {
    const cfg = cfgRef.current;
    if (!cfg?.mode_switch_allowed) {
      n.notify({ key: "msg:sim-howto", severity: "info", title: "Simulator runs on the laptop",
        message: "Start scripts\\Run-Sim-Laptop.cmd (or Run-GCS-Laptop.cmd, then Switch to simulator). This GCS is connected to real hardware and never switches to simulated data." });
      return;
    }
    const ok = await confirm({ title: "Switch to SIMULATED data?", typed: "SIM", danger: false,
      body: <p>The built-in simulator starts and everything is labelled <b>SIMULATED</b>. It never talks to the real flight controller. Switch back in Settings → Connections.</p> });
    if (!ok) return;
    try {
      await api("/api/mode", { body: { mode: "sim", confirm: true } });
      n.notify({ key: "msg:sim-on", severity: "info", title: "Simulator started", message: "Data is now SIMULATED and labelled as such." });
    } catch (e: any) {
      n.notify({ key: "msg:sim-fail", severity: "warning", title: "Could not start the simulator", message: e.message });
    }
  };

  useEffect(() => {
    const now = Date.now();
    const backend = subs.find((s) => s.name === "backend")!;
    const backendOk = backend.state === "CONNECTED";
    const sshFailing = subs.some((s) => s.name === "pi_ssh" && s.enabled && classify(s) === "fail" && !s.stale);
    for (const s of subs) {
      const ep = eps.current.get(s.name);
      if (!s.local && !backendOk) continue; // unknown while the backend is unreachable: keep notices as they are
      let c = s.enabled && s.actionable ? classify(s) : "ok";
      if (s.name === "pi_service" && sshFailing && c === "fail") c = "ok"; // implied by the Pi notice: no duplicate
      if (s.category === "disabled" || s.category === "offline") c = "ok";
      if (c === "pending") continue;
      if (c === "ok") {
        if (ep) {
          if (ep.notified) n.resolve(ep.key, s.enabled && s.actionable ? { title: `${s.label} reconnected`, message: s.detail } : undefined);
          eps.current.delete(s.name);
        }
        continue;
      }
      const key = `conn:${s.name}:${c}:${s.category || "x"}`;
      if (!ep || ep.key !== key) {
        if (ep?.notified) n.resolve(ep.key); // category changed: replace the notice, no success toast
        eps.current.set(s.name, { key, since: now, notified: false, fails: failCount(s) });
        continue;
      }
      const grace = s.name === "backend" ? 3000 : s.name === "tiles" ? 0 : 2000;
      const info = describe(s, piHost);
      const retry = { label: "Retry", kind: "retry" as const, run: async () => {
        const r = await retrySubsystem(s.name, liveRef.current);
        if (r.ok) n.resolve(key, { title: `${s.label} reconnected`, message: r.message });
        else {
          const msg = `Retry failed at ${new Date().toLocaleTimeString()}: ${r.message}`;
          manual.current.set(key, { msg, until: Date.now() + 15000 });
          n.notify({ key, severity: info.severity, title: info.title, message: msg, details: details(s), actions: [retry] });
        }
      } };
      if (!ep.notified && now - ep.since >= grace) {
        ep.notified = true;
        ep.fails = failCount(s);
        n.notify({ key, severity: info.severity, title: info.title, message: info.message, details: details(s), actions: [retry] });
        if (info.dialogWorthy) {
          const actions: NoticeAction[] = [retry];
          if (["pi_ssh", "pi_service", "mavlink"].includes(s.name)) actions.push({ label: "Use simulator", kind: "default", run: useSimulator });
          actions.push({ label: "Connection settings", kind: "default", run: () => { n.closeDialog(key); goSettings(); } });
          n.showDialog({ key, severity: info.severity, title: info.title, message: info.dialog, causes: s.causes, actions });
        }
      } else if (ep.notified && failCount(s) > ep.fails) {
        ep.fails = failCount(s); // another automatic attempt failed: same notice, count + 1
        const m = manual.current.get(key);
        n.notify({ key, severity: info.severity, title: info.title, message: m && m.until > now ? m.msg : info.message, details: details(s), actions: [retry] });
      }
    }
  }, [subs]); // eslint-disable-line react-hooks/exhaustive-deps

  return null;
}

function details(s: Subsystem): string {
  const lines = [`${s.label}: ${s.state}`, s.detail, `Last OK: ${ago(s.last_ok ? (s.local ? s.last_ok : s.last_ok * 1000) : null)}`];
  if (s.causes.length) lines.push("Possible causes:", ...s.causes.map((c) => `• ${c}`));
  return lines.join("\n");
}

// ---------------------------------------------------------------------------------- chips
export function ConnectionChips({ live, onOpen }: { live: LiveData; onOpen: () => void }) {
  const subs = useSubsystems(live);
  return (
    <div className="conn-chips" role="list" aria-label="Connection status">
      {subs.filter((s) => s.enabled || s.name === "mavlink" || s.name === "camera").map((s) => (
        <button key={s.name} role="listitem" className={`chip st-${s.state}${s.stale ? " is-stale" : ""}${!s.enabled ? " is-off" : ""}`}
          title={`${s.label}: ${s.state}${s.stale ? " (last known, backend unreachable)" : ""}\n${s.detail}`} onClick={onOpen}>
          <i className="dot" aria-hidden="true" />{SHORT[s.name] ?? s.name}
          <span className="chip-state">{!s.enabled ? "off" : s.stale ? "?" : s.state === "CONNECTED" ? "" : s.state.toLowerCase()}</span>
        </button>
      ))}
    </div>
  );
}
