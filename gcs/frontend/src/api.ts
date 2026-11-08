import { useCallback, useEffect, useRef, useState } from "react";
import type { EventItem, Status, Transfer } from "./types";

// The access token comes from the URL (?token=...) the backend prints at startup.
// It is kept for this browser tab only and never compiled into the bundle.
function readToken(): string {
  const url = new URL(window.location.href);
  const t = url.searchParams.get("token");
  if (t) {
    try { sessionStorage.setItem("gcs_token", t); } catch { /* storage unavailable */ }
    return t;
  }
  try { return sessionStorage.getItem("gcs_token") ?? ""; } catch { return ""; }
}

export const token = readToken();

export class ApiError extends Error {
  status: number;
  detail: unknown;
  constructor(status: number, message: string, detail?: unknown) {
    super(message);
    this.status = status;
    this.detail = detail;
  }
}

export async function api<T = any>(path: string, opts: { method?: string; body?: unknown; headers?: Record<string, string>; timeoutMs?: number } = {}): Promise<T> {
  // Every request is bounded, so a backend that vanished mid-request cannot hang a button forever.
  const ctl = new AbortController();
  const timer = window.setTimeout(() => ctl.abort(), opts.timeoutMs ?? 20000);
  let res: Response;
  try {
    res = await fetch(path, {
      method: opts.method ?? (opts.body !== undefined ? "POST" : "GET"),
      headers: { "Content-Type": "application/json", "X-GCS-Token": token, ...(opts.headers ?? {}) },
      body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
      signal: ctl.signal,
    });
  } catch (e: any) {
    throw new ApiError(0, e?.name === "AbortError" ? "GCS backend did not answer in time" : "GCS backend unreachable (offline?)");
  } finally {
    window.clearTimeout(timer);
  }
  if (!res.ok) {
    let detail: any = undefined;
    try { detail = (await res.json()).detail; } catch { /* not json */ }
    const msg = typeof detail === "string" ? detail : detail?.message ?? `${res.status} ${res.statusText}`;
    throw new ApiError(res.status, msg, detail);
  }
  const ct = res.headers.get("content-type") ?? "";
  return (ct.includes("json") ? res.json() : res.text()) as Promise<T>;
}

export const withToken = (path: string) => `${path}${path.includes("?") ? "&" : "?"}token=${encodeURIComponent(token)}`;

/** Download a server file (exports) without exposing the token in a visible link. */
export async function download(path: string, body?: unknown) {
  const res = await fetch(path, {
    method: body !== undefined ? "POST" : "GET",
    headers: { "Content-Type": "application/json", "X-GCS-Token": token },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) throw new ApiError(res.status, await res.text());
  const blob = await res.blob();
  const cd = res.headers.get("content-disposition") ?? "";
  const name = /filename="([^"]+)"/.exec(cd)?.[1] ?? path.split("/").pop() ?? "download";
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}

export function saveLocalFile(text: string, name: string, type = "application/json") {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([text], { type }));
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}

export type WsState = "connecting" | "open" | "stale" | "retrying" | "closed" | "unauthorized";

export interface WsInfo {
  attempts: number;
  failures: number;
  nextRetryAt: number | null;
  lastOpen: number | null;
  lastClose: number | null;
  lastError: string;
}

export interface LiveData {
  status: Status | null;
  ws: WsState;
  lastMessage: number;
  events: EventItem[];
  transfer: Transfer | null;
  info: WsInfo;
  /** Operator Retry: reconnect now (skips the backoff wait). Resolves true when the socket opens. */
  reconnectNow: () => Promise<boolean>;
}

/** Browser-side retry settings for the backend WebSocket (kept in this browser only). */
export function wsRetrySettings(): { base: number; max: number } {
  try {
    const v = JSON.parse(localStorage.getItem("gcs_ws_retry") ?? "{}");
    return { base: Math.min(Math.max(+v.base || 0.5, 0.2), 30), max: Math.min(Math.max(+v.max || 15, 1), 300) };
  } catch { return { base: 0.5, max: 15 }; }
}

export const WS_STALE_MS = 8000; // the backend sends at least a ping every 5 s

/**
 * WebSocket telemetry with bounded exponential backoff + jitter, stale detection and
 * a manual reconnect. Never more than one socket at a time.
 */
export function useLive(): LiveData {
  const [status, setStatus] = useState<Status | null>(null);
  const [ws, setWs] = useState<WsState>("connecting");
  const [lastMessage, setLast] = useState(0);
  const [events, setEvents] = useState<EventItem[]>([]);
  const [transfer, setTransfer] = useState<Transfer | null>(null);
  const [info, setInfo] = useState<WsInfo>({ attempts: 0, failures: 0, nextRetryAt: null, lastOpen: null, lastClose: null, lastError: "" });
  const ctl = useRef<{ sock: WebSocket | null; timer?: number; failures: number; attempts: number; stopped: boolean; last: number;
    waiters: ((ok: boolean) => void)[]; connect: () => void }>({ sock: null, failures: 0, attempts: 0, stopped: false, last: 0, waiters: [], connect: () => undefined });

  useEffect(() => {
    const c = ctl.current;
    c.stopped = false;
    const loadEvents = () => api<EventItem[]>("/api/events?limit=200").then(setEvents).catch(() => undefined);
    const settle = (ok: boolean) => { const w = c.waiters; c.waiters = []; w.forEach((f) => f(ok)); };
    const schedule = (reason: string) => {
      if (c.stopped) return;
      const { base, max } = wsRetrySettings();
      const d = Math.min(max, base * 2 ** Math.min(c.failures, 20)) * (0.75 + Math.random() * 0.5);
      c.failures += 1;
      const at = Date.now() + d * 1000;
      setWs("retrying");
      setInfo((i) => ({ ...i, failures: c.failures, nextRetryAt: at, lastClose: Date.now(), lastError: reason }));
      window.clearTimeout(c.timer);
      c.timer = window.setTimeout(connect, d * 1000);
    };
    const connect = () => {
      if (c.stopped) return;
      if (c.sock && (c.sock.readyState === WebSocket.CONNECTING || c.sock.readyState === WebSocket.OPEN)) return; // no duplicates
      window.clearTimeout(c.timer);
      c.attempts += 1;
      setWs(c.failures ? "retrying" : "connecting");
      setInfo((i) => ({ ...i, attempts: c.attempts, nextRetryAt: null }));
      const proto = location.protocol === "https:" ? "wss" : "ws";
      let sock: WebSocket;
      try {
        sock = new WebSocket(`${proto}://${location.host}/ws?token=${encodeURIComponent(token)}`);
      } catch (e: any) { schedule(String(e?.message ?? e)); settle(false); return; }
      c.sock = sock;
      sock.onopen = () => {
        if (c.sock !== sock) return;
        c.failures = 0; // reset the backoff after a successful connection
        c.last = Date.now();
        setLast(c.last);
        setWs("open");
        setInfo((i) => ({ ...i, failures: 0, lastOpen: Date.now(), nextRetryAt: null, lastError: "" }));
        loadEvents();
        settle(true);
      };
      sock.onmessage = (ev) => {
        if (c.sock !== sock) return;
        c.last = Date.now();
        setLast(c.last);
        let msg: any;
        try { msg = JSON.parse(ev.data); } catch { return; }
        if (msg.type === "telemetry") {
          setStatus(msg.data);
          if (msg.data.transfer) setTransfer(msg.data.transfer);
        } else if (msg.type === "event") setEvents((e) => [...e.slice(-499), msg.data]);
        else if (msg.type === "transfer") setTransfer(msg.data);
        setWs((w) => (w === "stale" ? "open" : w));
      };
      sock.onclose = (ev) => {
        if (c.sock !== sock) return;
        c.sock = null;
        if (c.stopped) return;
        if (ev.code === 4401) { setWs("unauthorized"); settle(false); return; }
        schedule(ev.code === 4000 ? "No data for 8 s (stale), reconnecting" : `Connection closed (code ${ev.code})`);
        settle(false);
      };
      sock.onerror = () => { /* onclose follows and handles the retry */ };
    };
    c.connect = connect;
    // stale-data watchdog: an open socket that stopped delivering data is closed and retried
    const watchdog = window.setInterval(() => {
      if (c.sock?.readyState === WebSocket.OPEN && Date.now() - c.last > WS_STALE_MS) {
        setWs("stale");
        c.sock.close(4000, "stale");
      }
    }, 1000);
    const online = () => { c.failures = 0; connect(); };
    const visible = () => { if (document.visibilityState === "visible" && !c.sock) connect(); };
    window.addEventListener("online", online);
    document.addEventListener("visibilitychange", visible);
    connect();
    return () => {
      c.stopped = true;
      window.clearTimeout(c.timer);
      window.clearInterval(watchdog);
      window.removeEventListener("online", online);
      document.removeEventListener("visibilitychange", visible);
      const s = c.sock;
      c.sock = null;
      s?.close();
      settle(false);
    };
  }, []);

  const reconnectNow = useCallback(() => new Promise<boolean>((resolve) => {
    const c = ctl.current;
    if (c.sock?.readyState === WebSocket.OPEN && Date.now() - c.last < WS_STALE_MS) { resolve(true); return; }
    const t = window.setTimeout(() => { c.waiters = c.waiters.filter((w) => w !== done); resolve(false); }, 6000);
    const done = (ok: boolean) => { window.clearTimeout(t); resolve(ok); };
    c.waiters.push(done);
    if (c.sock?.readyState === WebSocket.OPEN) { // stale socket: replace it now
      const old = c.sock;
      c.sock = null;
      old.close(4000, "stale");
      c.connect();
    } else if (!c.sock) c.connect(); // waiting for the backoff: skip the wait. An attempt in progress is joined.
  }), []);

  return { status, ws, lastMessage, events, transfer, info, reconnectNow };
}

export function useNow(intervalMs = 500) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const t = window.setInterval(() => setNow(Date.now()), intervalMs);
    return () => window.clearInterval(t);
  }, [intervalMs]);
  return now;
}

export const fmt = (v: number | null | undefined, digits = 1, unit = "") =>
  v === null || v === undefined || Number.isNaN(v) ? "—" : `${v.toFixed(digits)}${unit}`;

export const fmtTime = (s: number) => {
  const sign = s < 0 ? "-" : "";
  const a = Math.abs(Math.round(s));
  return `${sign}${Math.floor(a / 60)}:${String(a % 60).padStart(2, "0")}`;
};

export const fmtBytes = (b: number | null | undefined) => {
  if (b === null || b === undefined) return "—";
  const u = ["B", "KB", "MB", "GB", "TB"];
  let i = 0;
  let v = b;
  while (v >= 1024 && i < u.length - 1) { v /= 1024; i++; }
  return `${v.toFixed(i ? 1 : 0)} ${u[i]}`;
};
