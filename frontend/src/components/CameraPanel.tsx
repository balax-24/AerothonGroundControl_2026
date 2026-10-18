import { useCallback, useEffect, useRef, useState } from "react";
import { api, withToken } from "../api";
import type { Status } from "../types";
import { useToast } from "./Confirm";
import { useVisionState } from "./Connections";
import { Box, loadPersonModel, QrHit, scanQr } from "./vision";

const TRACK_MAX = 20;      // % gimbal speed cap while tracking (same as pi_manual.py)
const DEADBAND = 0.06;     // fraction of half-frame
const LOST_MS = 1000;      // stop tracking if the person is lost for 1 s

export default function CameraPanel({ st, full = false }: { st: Status | null; full?: boolean }) {
  const toast = useToast();
  const img = useRef<HTMLImageElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const wrap = useRef<HTMLDivElement>(null);
  const [nonce, setNonce] = useState(0);
  const [imgError, setImgError] = useState(false);
  const [loaded, setLoaded] = useState(false);
  const [detectOn, setDetectOn] = useState(false);
  const [qrOn, setQrOn] = useState(true);
  const [modelState, setModelState] = useState("off");
  const [people, setPeople] = useState<Box[]>([]);
  const [qrs, setQrs] = useState<QrHit[]>([]);
  const [selected, setSelected] = useState<Box | null>(null);
  const [tracking, setTracking] = useState(false);
  const [zoom, setZoom] = useState(1);
  const [obs, setObs] = useState("");
  const lastSeen = useRef(0);
  const visionReady = useVisionState().state === "CONNECTED";
  const lastQr = useRef<Record<string, number>>({});
  const cam = st?.camera;
  const g = cam?.gimbal;
  const builtin = cam?.mode === "builtin";
  const src = builtin ? withToken(`/api/camera/stream`) + `&n=${nonce}` : cam?.external_url || "";

  const reconnect = async () => {
    setImgError(false);
    setLoaded(false);
    try { await api("/api/camera/reconnect", { body: {} }); } catch { /* status shows it */ }
    setTimeout(() => setNonce((n) => n + 1), 1500);
  };

  // when the relay recovers, reload the browser stream once (video comes back without a click)
  const relayOk = !!cam?.video?.ok;
  const prevOk = useRef(relayOk);
  useEffect(() => {
    if (relayOk && !prevOk.current) { setImgError(false); setNonce((n) => n + 1); }
    prevOk.current = relayOk;
  }, [relayOk]);

  // auto-retry the browser stream if it errors while the relay reports frames
  useEffect(() => {
    if (imgError && cam?.video?.ok) {
      const t = setTimeout(() => { setImgError(false); setNonce((n) => n + 1); }, 2000);
      return () => clearTimeout(t);
    }
  }, [imgError, cam?.video?.ok]);

  const gimbal = useCallback(async (path: string, body: unknown = {}) => {
    try { await api(`/api/gimbal/${path}`, { body }); } catch (e: any) { toast("err", e.message); }
  }, [toast]);

  // ---- detection loop
  useEffect(() => {
    if (!detectOn) { setPeople([]); return; }
    let stop = false;
    setModelState("loading");
    loadPersonModel().then((model) => {
      setModelState("ready");
      const loop = async () => {
        if (stop) return;
        const el = img.current;
        if (el && el.naturalWidth) {
          try {
            const preds: Box[] = await model.detect(el, 10, 0.45);
            setPeople(preds.filter((p) => p.class === "person"));
          } catch { /* frame not ready */ }
        }
        setTimeout(loop, 180);
      };
      loop();
    }).catch(() => setModelState("unavailable: needs internet for TF.js. Raw video still works"));
    return () => { stop = true; };
  }, [detectOn, visionReady]);

  // ---- QR loop
  useEffect(() => {
    if (!qrOn) { setQrs([]); return; }
    let stop = false;
    const loop = async () => {
      if (stop) return;
      const el = img.current;
      if (el && el.naturalWidth && builtin) {
        try {
          const hits = await scanQr(el);
          setQrs(hits);
          const now = Date.now();
          for (const h of hits) {
            if (h.value && (now - (lastQr.current[h.value] ?? 0)) > 10000) {
              lastQr.current[h.value] = now;
              api("/api/detections", { body: { kind: "qr", value: h.value, snapshot: true } }).catch(() => undefined);
              toast("info", `QR decoded: ${h.value}`);
            }
          }
        } catch { /* cross-origin or not ready */ }
      }
      setTimeout(loop, 300);
    };
    loop();
    return () => { stop = true; };
  }, [qrOn, builtin, toast]);

  // ---- tracking: steer the GIMBAL only (never the aircraft)
  useEffect(() => {
    if (!tracking || !selected) return;
    const el = img.current;
    if (!el) return;
    const W = el.naturalWidth, H = el.naturalHeight;
    const [sx, sy, sw, sh] = selected.bbox;
    const scx = sx + sw / 2, scy = sy + sh / 2;
    let best: Box | null = null;
    let bestD = Infinity;
    for (const p of people) {
      const [x, y, w, h] = p.bbox;
      const d = Math.hypot(x + w / 2 - scx, y + h / 2 - scy);
      if (d < bestD && d < Math.max(W, H) * 0.24) { best = p; bestD = d; }
    }
    const now = Date.now();
    if (best) {
      lastSeen.current = now;
      setSelected(best);
      const [x, y, w, h] = best.bbox;
      const ex = (x + w / 2 - W / 2) / (W / 2);
      const ey = (y + h / 2 - H / 2) / (H / 2);
      const yaw = Math.abs(ex) < DEADBAND ? 0 : Math.max(-TRACK_MAX, Math.min(TRACK_MAX, Math.round(ex * 40)));
      const pitch = Math.abs(ey) < DEADBAND ? 0 : Math.max(-TRACK_MAX, Math.min(TRACK_MAX, Math.round(-ey * 40)));
      gimbal("move", { yaw, pitch });
    } else if (now - lastSeen.current > LOST_MS) {
      setTracking(false);
      setSelected(null);
      gimbal("stop");
      toast("info", "Tracking stopped: person lost for 1 s");
    }
  }, [people]); // eslint-disable-line react-hooks/exhaustive-deps

  // ---- draw overlays
  useEffect(() => {
    const c = canvas.current, el = img.current;
    if (!c || !el || !el.naturalWidth) return;
    if (c.width !== el.naturalWidth) { c.width = el.naturalWidth; c.height = el.naturalHeight; }
    const ctx = c.getContext("2d")!;
    ctx.clearRect(0, 0, c.width, c.height);
    const lw = Math.max(2, c.width / 300);
    ctx.font = `${Math.max(14, c.width / 55)}px system-ui`;
    for (const p of people) {
      const [x, y, w, h] = p.bbox;
      const sel = selected && Math.abs(selected.bbox[0] - x) < 1 && Math.abs(selected.bbox[1] - y) < 1;
      ctx.strokeStyle = sel ? "#ef4444" : "#22c55e";
      ctx.lineWidth = lw;
      ctx.strokeRect(x, y, w, h);
      ctx.fillStyle = sel ? "#ef4444" : "#15803d";
      const label = `Person ${Math.round(p.score * 100)}%`;
      ctx.fillRect(x, y - 22, ctx.measureText(label).width + 10, 22);
      ctx.fillStyle = "#fff";
      ctx.fillText(label, x + 5, y - 6);
    }
    for (const q of qrs) {
      if (!q.box) continue;
      const [x, y, w, h] = q.box;
      ctx.strokeStyle = "#38bdf8";
      ctx.lineWidth = lw;
      ctx.strokeRect(x, y, w, h);
      ctx.fillStyle = "#0369a1";
      const label = `QR: ${q.value.slice(0, 40)}`;
      ctx.fillRect(x, y + h, ctx.measureText(label).width + 10, 22);
      ctx.fillStyle = "#fff";
      ctx.fillText(label, x + 5, y + h + 16);
    }
    // crosshair
    ctx.strokeStyle = "rgba(255,255,255,0.5)";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(c.width / 2 - 20, c.height / 2); ctx.lineTo(c.width / 2 + 20, c.height / 2);
    ctx.moveTo(c.width / 2, c.height / 2 - 20); ctx.lineTo(c.width / 2, c.height / 2 + 20);
    ctx.stroke();
  }, [people, qrs, selected]);

  const onCanvasClick = (e: React.MouseEvent<HTMLCanvasElement>) => {
    const c = canvas.current!;
    const r = c.getBoundingClientRect();
    // object-fit: contain math
    const scale = Math.min(r.width / c.width, r.height / c.height);
    const ox = (r.width - c.width * scale) / 2, oy = (r.height - c.height * scale) / 2;
    const x = (e.clientX - r.left - ox) / scale, y = (e.clientY - r.top - oy) / scale;
    const hit = people.find((p) => x >= p.bbox[0] && x <= p.bbox[0] + p.bbox[2] && y >= p.bbox[1] && y <= p.bbox[1] + p.bbox[3]);
    setSelected(hit ?? null);
  };

  // ---- keyboard gimbal control (camera page only)
  useEffect(() => {
    if (!full || !g) return;
    const held = new Set<string>();
    let timer: number | undefined;
    const send = () => {
      const yaw = (held.has("ArrowRight") ? 1 : 0) - (held.has("ArrowLeft") ? 1 : 0);
      const pitch = (held.has("ArrowUp") ? 1 : 0) - (held.has("ArrowDown") ? 1 : 0);
      gimbal("move", { yaw: yaw * 20, pitch: pitch * 20 });
    };
    const down = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement).tagName === "INPUT" || tracking) return;
      if (e.key.startsWith("Arrow")) {
        e.preventDefault();
        if (!held.has(e.key)) { held.add(e.key); send(); window.clearInterval(timer); timer = window.setInterval(send, 150); }
      } else if (e.key === " ") { e.preventDefault(); gimbal("center"); }
    };
    const up = (e: KeyboardEvent) => {
      if (held.delete(e.key) && held.size === 0) { window.clearInterval(timer); gimbal("stop"); }
    };
    window.addEventListener("keydown", down);
    window.addEventListener("keyup", up);
    return () => { window.removeEventListener("keydown", down); window.removeEventListener("keyup", up); window.clearInterval(timer); };
  }, [full, g, gimbal, tracking]);

  const hold = (yaw: number, pitch: number) => {
    let t: number | undefined;
    return {
      onPointerDown: (e: React.PointerEvent) => { if (tracking) return; (e.target as HTMLElement).setPointerCapture?.(e.pointerId); gimbal("move", { yaw, pitch }); t = window.setInterval(() => gimbal("move", { yaw, pitch }), 150); },
      onPointerUp: () => { window.clearInterval(t); gimbal("stop"); },
      onPointerCancel: () => { window.clearInterval(t); gimbal("stop"); },
    };
  };

  const logObservation = async () => {
    if (!obs.trim()) return;
    try {
      await api("/api/detections", { body: { kind: "observation", value: obs.trim(), snapshot: true } });
      toast("ok", "Observation logged with position and snapshot");
      setObs("");
    } catch (e: any) { toast("err", e.message); }
  };

  const fullscreen = () => { wrap.current?.requestFullscreen?.().catch(() => undefined); };

  let overlay = "";
  if (!cam) overlay = "Waiting for backend…";
  else if (cam.mode === "off") overlay = `Camera not available here: ${cam.off_reason || "CAMERA_MODE=off"}`;
  else if (builtin && !cam.video?.ok) overlay = `No video: ${cam.video?.error || "waiting for stream"}`;
  else if (imgError) overlay = "Browser lost the stream, retrying…";
  else if (!loaded) overlay = "Loading video…";

  return (
    <div className={`panel camera ${full ? "full" : ""}`}>
      <div className="video" ref={wrap}>
        {src && <img ref={img} key={nonce} src={src} crossOrigin={builtin ? undefined : "anonymous"} alt="Camera"
          onLoad={() => { setLoaded(true); setImgError(false); }} onError={() => setImgError(true)} />}
        <canvas ref={canvas} onClick={onCanvasClick} />
        {overlay && <div className="video-msg">{overlay}</div>}
        {cam?.simulated_source && <div className="video-tag">SIMULATED VIDEO SOURCE</div>}
        <div className="video-btns">
          <button onClick={reconnect} title="Restart the relay and reload">⟳</button>
          <button onClick={fullscreen} title="Full screen">⛶</button>
        </div>
      </div>
      <div className="cam-status small">
        {cam?.video && <span>Relay: {cam.video.ok ? `${cam.video.frame_age}s` : "no frames"} · restarts {cam.video.restarts} · viewers {cam.video.clients}</span>}
        {g ? <span> · SIYI SDK: {g.sdk_responding ? "responding" : "no reply"}{g.attitude ? ` · yaw ${g.attitude.yaw}° pitch ${g.attitude.pitch}°` : ""}</span>
          : builtin && <span> · Gimbal control not available in this mode</span>}
      </div>
      {full && (
        <div className="cam-controls">
          <div className="row wrap gap">
            <label className="inline"><input type="checkbox" checked={qrOn} onChange={(e) => setQrOn(e.target.checked)} /> QR scanner</label>
            <label className="inline"><input type="checkbox" checked={detectOn} onChange={(e) => setDetectOn(e.target.checked)} /> Person detection <span className="muted">({modelState})</span></label>
            <button disabled={!selected || !g} className={tracking ? "btn-danger" : "btn-primary"}
              onClick={() => { if (tracking) { setTracking(false); gimbal("stop"); } else { lastSeen.current = Date.now(); gimbal("mode", { mode: 3 }); setTracking(true); } }}>
              {tracking ? "Stop tracking" : "Track selected person (gimbal only)"}
            </button>
          </div>
          {g && (
            <div className="gimbal">
              <div className="dpad">
                <span /><button {...hold(0, 20)}>▲</button><span />
                <button {...hold(-20, 0)}>◀</button><button onClick={() => gimbal("center")}>Center</button><button {...hold(20, 0)}>▶</button>
                <span /><button {...hold(0, -20)}>▼</button><span />
              </div>
              <div className="col gap">
                <div className="row gap">
                  <button onClick={() => gimbal("mode", { mode: 3 })}>Lock</button>
                  <button onClick={() => gimbal("mode", { mode: 4 })}>Follow</button>
                  <button onClick={() => gimbal("mode", { mode: 5 })}>FPV</button>
                </div>
                <label className="inline">Zoom {zoom.toFixed(1)}×
                  <input type="range" min={1} max={6} step={0.1} value={zoom} onChange={(e) => setZoom(+e.target.value)} onPointerUp={() => gimbal("zoom", { zoom })} />
                </label>
                <span className="small muted">Arrow keys move, Space centers. Speed capped at {g.max_speed}%. Test with the aircraft secured.</span>
              </div>
            </div>
          )}
          <div className="row gap">
            <input className="grow" placeholder="Observation (Mission 1 aerial survey): e.g. red triangle, water tank…" value={obs}
              onChange={(e) => setObs(e.target.value)} onKeyDown={(e) => e.key === "Enter" && logObservation()} />
            <button onClick={logObservation}>Log observation</button>
          </div>
        </div>
      )}
    </div>
  );
}
