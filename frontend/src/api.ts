import { useEffect, useRef, useState } from "react";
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

export async function api<T = any>(path: string, opts: { method?: string; body?: unknown; headers?: Record<string, string> } = {}): Promise<T> {
  const res = await fetch(path, {
    method: opts.method ?? (opts.body !== undefined ? "POST" : "GET"),
    headers: { "Content-Type": "application/json", "X-GCS-Token": token, ...(opts.headers ?? {}) },
    body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
  });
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

export type WsState = "connecting" | "open" | "closed" | "unauthorized";

export interface LiveData {
  status: Status | null;
  ws: WsState;
  lastMessage: number;
  events: EventItem[];
  transfer: Transfer | null;
}

/** WebSocket telemetry with automatic reconnect. Data older than 2 s is flagged by the UI as stale. */
export function useLive(): LiveData {
  const [status, setStatus] = useState<Status | null>(null);
  const [ws, setWs] = useState<WsState>("connecting");
  const [lastMessage, setLast] = useState(0);
  const [events, setEvents] = useState<EventItem[]>([]);
  const [transfer, setTransfer] = useState<Transfer | null>(null);
  const retry = useRef(0);

  useEffect(() => {
    let sock: WebSocket | null = null;
    let timer: number | undefined;
    let stopped = false;
    api<EventItem[]>("/api/events?limit=200").then(setEvents).catch(() => undefined);

    const connect = () => {
      setWs("connecting");
      const proto = location.protocol === "https:" ? "wss" : "ws";
      sock = new WebSocket(`${proto}://${location.host}/ws?token=${encodeURIComponent(token)}`);
      sock.onopen = () => { retry.current = 0; setWs("open"); };
      sock.onmessage = (ev) => {
        const msg = JSON.parse(ev.data);
        setLast(Date.now());
        if (msg.type === "telemetry") {
          setStatus(msg.data);
          if (msg.data.transfer) setTransfer(msg.data.transfer);
        } else if (msg.type === "event") setEvents((e) => [...e.slice(-499), msg.data]);
        else if (msg.type === "transfer") setTransfer(msg.data);
      };
      sock.onclose = (ev) => {
        if (stopped) return;
        if (ev.code === 4401) { setWs("unauthorized"); return; }
        setWs("closed");
        const delay = Math.min(5000, 500 * 2 ** retry.current++);
        timer = window.setTimeout(connect, delay);
      };
      sock.onerror = () => sock?.close();
    };
    connect();
    return () => { stopped = true; window.clearTimeout(timer); sock?.close(); };
  }, []);

  return { status, ws, lastMessage, events, transfer };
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
