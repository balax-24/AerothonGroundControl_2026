import { useEffect, useMemo, useState } from "react";
import { api, download, fmt, fmtBytes, LiveData, withToken } from "../api";
import CameraPanel from "../components/CameraPanel";
import ConnectionPanel from "../components/ConnectionPanel";
import { useConfirm, useToast } from "../components/Confirm";
import type { Config } from "../types";

// ---------------------------------------------------------------- Camera
export function CameraPage({ live }: { live: LiveData }) {
  const [dets, setDets] = useState<any[]>([]);
  const toast = useToast();
  const confirm = useConfirm();
  const load = () => api<any[]>("/api/detections").then(setDets).catch(() => undefined);
  useEffect(() => { load(); const t = window.setInterval(load, 3000); return () => window.clearInterval(t); }, []);
  return (
    <div className="camera-page">
      <CameraPanel st={live.status} full />
      <aside className="panel det-log">
        <div className="row gap"><h4 className="grow">QR codes and observations</h4>
          <button onClick={() => download("/api/detections/export")}>CSV</button>
          <button onClick={async () => { if (await confirm({ title: "Clear the detection log?", danger: true })) { await api("/api/detections", { method: "DELETE" }); load(); toast("ok", "Cleared"); } }}>Clear</button>
        </div>
        <p className="small muted">Each entry stores time, vehicle position (only if valid) and a camera snapshot. Decoded QR codes are logged automatically (repeat reads within 10 s are ignored).</p>
        {dets.map((d) => (
          <div key={d.id} className={`det ${d.kind}`}>
            <div className="row gap"><b>{d.kind.toUpperCase()}</b><span className="grow">{d.value}</span><span className="small">{new Date(d.ts * 1000).toLocaleTimeString()}</span></div>
            <div className="small muted">{d.lat != null ? `${d.lat.toFixed(6)}, ${d.lon.toFixed(6)} @ ${fmt(d.alt_rel, 1, " m")}` : "no valid position"}</div>
            {d.snapshot && <a href={withToken(`/api/snapshots/${d.snapshot}`)} target="_blank" rel="noreferrer"><img className="thumb" src={withToken(`/api/snapshots/${d.snapshot}`)} alt="" /></a>}
          </div>
        ))}
        {!dets.length && <p className="muted">Nothing logged yet.</p>}
      </aside>
    </div>
  );
}

// ---------------------------------------------------------------- Preflight (failsafes + params)
export function PreflightPage({ live, config }: { live: LiveData; config: Config | null }) {
  const toast = useToast();
  const confirm = useConfirm();
  const [checks, setChecks] = useState<any[]>([]);
  const [params, setParams] = useState<Record<string, number>>({});
  const [pstatus, setPstatus] = useState<any>(null);
  const [filter, setFilter] = useState("");
  const [edit, setEdit] = useState<{ name: string; value: string } | null>(null);
  const [backups, setBackups] = useState<string[]>([]);
  const [manual, setManual] = useState<Record<string, boolean>>(() => { try { return JSON.parse(localStorage.getItem("gcs_checklist") ?? "{}"); } catch { return {}; } });
  const st = live.status;

  const load = async () => {
    try {
      const [c, p, b] = await Promise.all([api("/api/params/failsafe"), api("/api/params"), api("/api/params/backups")]);
      setChecks(c); setParams(p.params); setPstatus(p.status); setBackups(b);
    } catch { /* offline */ }
  };
  useEffect(() => { load(); }, []);
  useEffect(() => { if (st?.params.state && st.params.state !== "running") load(); }, [st?.params.state]);

  const fetchParams = async () => { try { await api("/api/params/fetch", { body: {} }); toast("info", "Fetching parameters…"); } catch (e: any) { toast("err", e.message); } };
  const setParam = async () => {
    if (!edit) return;
    const value = Number(edit.value);
    if (!Number.isFinite(value)) { toast("err", "Not a number"); return; }
    const ok = await confirm({ title: `Change ${edit.name}`, typed: "CHANGE", danger: true,
      body: <p>{edit.name}: <b>{params[edit.name]}</b> → <b>{value}</b>. The old value is backed up first and the change is only reported after the vehicle echoes it. Never change parameters you have not checked in the ArduPilot docs.</p> });
    if (!ok) return;
    try {
      const r = await api("/api/params/set", { body: { name: edit.name, value, confirm: true } });
      toast(r.ok ? "ok" : "err", r.ok ? `${edit.name} = ${r.value} (backup ${r.backup})` : r.message);
      setEdit(null); load();
    } catch (e: any) { toast("err", e.message); }
  };

  const toggle = (k: string) => setManual((m) => { const n = { ...m, [k]: !m[k] }; try { localStorage.setItem("gcs_checklist", JSON.stringify(n)); } catch { /* ignore */ } return n; });
  const MANUAL = [
    "Propellers off for bench tests / secured for flight", "Battery charged, secured, voltage checked", "Payload attached and release bench-tested",
    "RC transmitter on, failsafe tested, range check done", "FPV / camera feed visible", "Geofence uploaded and confirmed on vehicle",
    "Mission uploaded, downloaded back and compared", "Home position set, GPS 3D fix, sats OK", "Motor direction and arming/disarming checked",
    "Flight area and take-off zone clear", "Flight data recording running (REC)", "Pilot ready to take over in manual mode",
  ];
  const shown = useMemo(() => Object.entries(params).filter(([k]) => k.toLowerCase().includes(filter.toLowerCase())).slice(0, 400), [params, filter]);

  return (
    <div className="page-grid">
      <section className="panel">
        <div className="row gap"><h4 className="grow">Failsafe checks (rulebook 5.4 item 6)</h4><button onClick={fetchParams}>Fetch parameters</button></div>
        <p className="small muted">Read from the vehicle's parameters. Nothing here changes the vehicle. {pstatus?.message}</p>
        {checks.map((c) => (
          <div key={c.key} className={`check ${c.status}`}><b>{c.status.toUpperCase()}</b> <span>{c.title}</span><div className="small">{c.detail}</div></div>
        ))}
        {!checks.length && <p className="muted">Fetch parameters to evaluate.</p>}
        <p className="small muted">Live fence status: {st?.fence_origin ? `using ${st.fence_origin}` : "no fence loaded"}.</p>
      </section>
      <section className="panel">
        <h4>Operator checklist</h4>
        {MANUAL.map((m) => <label key={m} className="check-row"><input type="checkbox" checked={!!manual[m]} onChange={() => toggle(m)} /> {m}</label>)}
        <button onClick={() => { setManual({}); try { localStorage.removeItem("gcs_checklist"); } catch { /* ignore */ } }}>Reset checklist</button>
      </section>
      <section className="panel wide">
        <div className="row gap wrap">
          <h4 className="grow">Parameters ({Object.keys(params).length})</h4>
          <input placeholder="Filter…" value={filter} onChange={(e) => setFilter(e.target.value)} />
          {backups[0] && <button onClick={() => download(`/api/params/backups/${backups[0]}`)}>Download latest backup</button>}
        </div>
        <p className="small muted">{config?.param_writes_enabled ? "Editing enabled (ALLOW_PARAM_WRITES=true). Every change is backed up and logged." : "Read-only. Set ALLOW_PARAM_WRITES=true to allow confirmed edits."}</p>
        <div className="params">
          {shown.map(([k, v]) => (
            <div key={k} className="prow">
              <span className="pname">{k}</span>
              {edit?.name === k ? (
                <>
                  <input value={edit.value} onChange={(e) => setEdit({ name: k, value: e.target.value })} style={{ width: 90 }} autoFocus />
                  <button onClick={setParam}>Write</button><button onClick={() => setEdit(null)}>Cancel</button>
                </>
              ) : (
                <>
                  <span className="pval">{Number.isInteger(v) ? v : v.toPrecision(6)}</span>
                  {config?.param_writes_enabled && <button onClick={() => setEdit({ name: k, value: String(v) })}>Edit</button>}
                </>
              )}
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}

// ---------------------------------------------------------------- System (Pi health)
export function SystemPage({ live, config }: { live: LiveData; config: Config | null }) {
  const [sys, setSys] = useState<any>(null);
  const [err, setErr] = useState("");
  const [adminTok, setAdminTok] = useState("");
  const toast = useToast();
  const confirm = useConfirm();
  useEffect(() => {
    const load = () => api("/api/system").then((s) => { setSys(s); setErr(""); }).catch((e) => setErr(e.message));
    load();
    const t = window.setInterval(load, 2000);
    return () => window.clearInterval(t);
  }, []);
  const restart = async (name: string) => {
    if (!(await confirm({ title: `Restart service ${name}?`, typed: "RESTART", danger: true, body: "Restarting the GCS service drops telemetry for a few seconds. Never do this in flight." }))) return;
    try { const r = await api("/api/system/service/restart", { body: { name, confirm: true }, headers: { "X-GCS-Admin": adminTok } }); toast(r.ok ? "ok" : "err", r.message); }
    catch (e: any) { toast("err", e.message); }
  };
  const st = live.status;
  const cam = st?.camera;
  const bar = (pct: number | null | undefined, warn = 70, bad = 90) => (
    <div className="bar"><i className={pct != null && pct > bad ? "bad" : pct != null && pct > warn ? "warn" : ""} style={{ width: `${pct ?? 0}%` }} /></div>
  );
  if (!sys) return <div className="panel">{err ? `System info unavailable: ${err}` : "Loading…"}</div>;
  return (
    <div className="page-grid">
      <section className="panel">
        <h4>{sys.hostname} <span className="muted small">{sys.model}</span></h4>
        <p className="small muted">{sys.os} · Python {sys.python}</p>
        <div className="kv"><span>CPU</span><b>{fmt(sys.cpu_percent, 0, "%")}</b>{bar(sys.cpu_percent)}</div>
        <div className="kv"><span>Load</span><b>{sys.load?.join(" / ") ?? "—"}</b></div>
        <div className="kv"><span>Temperature</span><b className={sys.temp_c > 80 ? "bad" : sys.temp_c > 70 ? "warn" : ""}>{fmt(sys.temp_c, 1, " °C")}</b>{bar(sys.temp_c, 70, 80)}</div>
        <div className="kv"><span>Memory</span><b>{fmtBytes(sys.mem_used)} / {fmtBytes(sys.mem_total)}</b>{bar(sys.mem_percent)}</div>
        <div className="kv"><span>Disk</span><b>{fmtBytes(sys.disk_used)} / {fmtBytes(sys.disk_total)}</b>{bar(sys.disk_percent, 80, 95)}</div>
        <div className="kv"><span>Uptime</span><b>{Math.floor(sys.uptime_s / 3600)} h {Math.floor((sys.uptime_s % 3600) / 60)} min</b></div>
        <div className="kv"><span>GCS process</span><b>{fmt(sys.gcs_cpu_percent, 0, "% CPU")} · {fmtBytes(sys.gcs_rss)} · up {Math.floor(sys.gcs_uptime_s / 60)} min</b></div>
        <div className="kv"><span>ffmpeg relay</span><b>{sys.ffmpeg.length ? sys.ffmpeg.map((f: any) => `pid ${f.pid} ${fmtBytes(f.rss)}`).join(", ") : "not running"}</b></div>
        {sys.throttled && <div className={`kv ${sys.throttled.active.length ? "bad" : ""}`}><span>Pi power</span><b>{sys.throttled.active.join(", ") || "OK"}{sys.throttled.history.length ? ` (since boot: ${sys.throttled.history.join(", ")})` : ""}</b></div>}
      </section>
      <section className="panel">
        <h4>Network</h4>
        <div className="kv"><span>Default route</span><b>{sys.default_route ?? "—"}</b></div>
        {sys.wifi && <div className="kv"><span>Wi-Fi</span><b>{sys.wifi.iface} {sys.wifi.level_dbm} dBm</b></div>}
        {sys.interfaces.map((i: any) => (
          <div key={i.name} className="kv"><span>{i.name}</span><b className={i.up ? "" : "muted"}>{i.ipv4.join(", ") || "no IPv4"} {i.up ? "" : "(down)"}</b></div>
        ))}
        <h4>Links</h4>
        <div className="kv"><span>MAVLink</span><b className={st?.link.connected ? "" : "bad"}>{st?.link.connected ? `${st.link.port} · ${st.link.rx_rate} msg/s · loss ${st.link.loss_pct}%` : `down: ${st?.link.error}`}</b></div>
        <div className="kv"><span>Heartbeat</span><b className={st?.fresh.heartbeat_ok ? "" : "bad"}>{st?.fresh.heartbeat_age != null ? `${st.fresh.heartbeat_age}s ago` : "never"}</b></div>
        <div className="kv"><span>Telemetry log</span><b>{st?.link.tlog ?? "—"}</b></div>
        <div className="kv"><span>Camera relay</span><b className={cam?.video?.ok ? "" : "bad"}>{cam?.video ? (cam.video.ok ? `${cam.video.frames} frames` : cam.video.error) : cam?.mode}</b></div>
        <div className="kv"><span>SIYI SDK</span><b>{cam?.gimbal ? (cam.gimbal.sdk_responding ? `responding (${cam.gimbal.target})` : `no reply from ${cam.gimbal.target}`) : "not enabled"}</b></div>
      </section>
      <section className="panel">
        <h4>Services</h4>
        {sys.services.map((s: any) => (
          <div key={s.name} className="row gap"><span className="grow">{s.name}</span><b className={s.state === "active" ? "ok-text" : "bad"}>{s.state}</b>
            {config?.management_enabled && <button onClick={() => restart(s.name)}>Restart</button>}</div>
        ))}
        {config?.management_enabled ? (
          <label className="inline small">Admin token <input type="password" value={adminTok} onChange={(e) => setAdminTok(e.target.value)} /></label>
        ) : <p className="small muted">Management actions disabled (GCS_ADMIN_TOKEN not set). This page is read-only.</p>}
      </section>
    </div>
  );
}

// ---------------------------------------------------------------- Logs
export function LogsPage({ live }: { live: LiveData }) {
  const [tab, setTab] = useState<"events" | "app" | "flights">("events");
  const [cat, setCat] = useState("");
  const [logs, setLogs] = useState<any[]>([]);
  const [flights, setFlights] = useState<any[]>([]);
  const [tlogs, setTlogs] = useState<any[]>([]);
  const [note, setNote] = useState("");
  const toast = useToast();
  useEffect(() => {
    if (tab === "app") {
      const load = () => api("/api/logs?limit=800").then(setLogs).catch(() => undefined);
      load();
      const t = window.setInterval(load, 2000);
      return () => window.clearInterval(t);
    }
    if (tab === "flights") {
      api("/api/flights").then(setFlights).catch(() => undefined);
      api("/api/tlogs").then(setTlogs).catch(() => undefined);
    }
  }, [tab]);
  const evs = live.events.filter((e) => !cat || e.category === cat).slice().reverse();
  const cats = Array.from(new Set(live.events.map((e) => e.category))).sort();
  const addNote = async () => {
    if (!note.trim()) return;
    try { await api("/api/events", { body: { message: note.trim() } }); setNote(""); } catch (e: any) { toast("err", e.message); }
  };
  const rec = async (action: string) => { try { await api("/api/flights/record", { body: { action } }); toast("ok", `Recording ${action}`); api("/api/flights").then(setFlights); } catch (e: any) { toast("err", e.message); } };
  return (
    <div className="panel logs">
      <div className="row gap wrap">
        <nav className="tabs">
          <button className={tab === "events" ? "on" : ""} onClick={() => setTab("events")}>Event timeline</button>
          <button className={tab === "app" ? "on" : ""} onClick={() => setTab("app")}>Application log</button>
          <button className={tab === "flights" ? "on" : ""} onClick={() => setTab("flights")}>Flight data</button>
        </nav>
        {tab === "events" && <>
          <select value={cat} onChange={(e) => setCat(e.target.value)}><option value="">All categories</option>{cats.map((c) => <option key={c}>{c}</option>)}</select>
          <button onClick={() => download("/api/events/export")}>Export CSV</button>
          <input className="grow" placeholder="Add operator note to the timeline…" value={note} onChange={(e) => setNote(e.target.value)} onKeyDown={(e) => e.key === "Enter" && addNote()} />
        </>}
        {tab === "app" && <button onClick={() => download("/api/logs/export")}>Download gcs.log</button>}
      </div>
      {tab === "events" && <div className="log-list">{evs.map((e) => (
        <div key={e.id} className={`ev ${e.severity}`}><span className="t">{new Date(e.ts * 1000).toLocaleTimeString()}</span><span className="c">{e.category}</span>{e.message}</div>))}</div>}
      {tab === "app" && <div className="log-list mono">{logs.slice().reverse().map((l) => (
        <div key={l.id} className={`ev ${l.level}`}><span className="t">{new Date(l.ts * 1000).toLocaleTimeString()}</span><span className="c">{l.level}</span>{l.logger}: {l.message}</div>))}</div>}
      {tab === "flights" && (
        <div>
          <p className="small muted">Recording starts automatically on arming and stops 5 s after disarming. Rulebook (Mission 2): the UAS should record flight data and share it with the jury.</p>
          <div className="row gap"><button onClick={() => rec("start")}>Start manual recording</button><button onClick={() => rec("stop")}>Stop</button></div>
          <table className="tbl">
            <thead><tr><th>#</th><th>Start</th><th>Duration</th><th>Source</th><th>Samples</th><th>Export</th></tr></thead>
            <tbody>{flights.map((f) => (
              <tr key={f.id}><td>{f.id}</td><td>{new Date(f.started * 1000).toLocaleString()}</td>
                <td>{f.ended ? `${Math.round(f.ended - f.started)} s` : "recording"}</td><td>{f.source}</td><td>{f.samples}</td>
                <td className="nowrap">{["csv", "kml", "geojson"].map((x) => <button key={x} onClick={() => download(`/api/flights/${f.id}/export?fmt=${x}`)}>{x}</button>)}</td></tr>))}</tbody>
          </table>
          <h4>Raw MAVLink telemetry logs (.tlog, opens in Mission Planner / MAVExplorer)</h4>
          <table className="tbl"><tbody>{tlogs.map((t) => (
            <tr key={t.name}><td>{t.name}</td><td>{fmtBytes(t.size)}</td><td><button onClick={() => download(`/api/tlogs/${t.name}`)}>Download</button></td></tr>))}</tbody></table>
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------- Settings
export function SettingsPage({ live, config, reload }: { live: LiveData; config: Config | null; reload: () => void }) {
  const toast = useToast();
  const [th, setTh] = useState<Record<string, number>>({});
  const [lim, setLim] = useState<Record<string, number>>({});
  useEffect(() => { if (config) { setTh(config.thresholds); setLim(config.limits); } }, [config]);
  const LABELS: Record<string, string> = {
    battery_low_v: "Battery low (V)", battery_critical_v: "Battery critical (V)", battery_low_pct: "Battery low (%)",
    battery_critical_pct: "Battery critical (%)", min_satellites: "Minimum satellites", max_hdop: "Maximum HDOP",
    obstacle_warn_m: "Obstacle warning (m)", max_alt_rel_m: "Altitude warning (m above home)", fence_margin_m: "Fence / red-zone margin (m)",
    mission_time_s: "Mission slot (s)", mission_time_warn_s: "Slot warning before end (s)",
    max_alt_m: "Mission max altitude (m)", min_alt_m: "Mission min altitude (m)", max_leg_m: "Max leg length (m)", max_items: "Max mission items",
  };
  const save = async () => {
    try {
      await api("/api/settings/thresholds", { method: "PUT", body: th });
      await api("/api/settings/limits", { method: "PUT", body: lim });
      toast("ok", "Saved"); reload();
    } catch (e: any) { toast("err", e.message); }
  };
  if (!config) return (
    <div className="page-grid">
      <ConnectionPanel live={live} config={config} reload={reload} />
      <section className="panel"><h4>Thresholds and limits</h4><p className="muted">Shown when the GCS backend answers. Connection settings above work offline.</p></section>
    </div>
  );
  return (
    <div className="page-grid">
      <ConnectionPanel live={live} config={config} reload={reload} />
      <section className="panel">
        <h4>Warning thresholds</h4>
        <p className="small muted">Operator defaults, not validated competition limits. Set them for your battery and field.</p>
        {Object.keys(config.threshold_defaults).map((k) => (
          <label key={k} className="kv"><span>{LABELS[k] ?? k}</span><input type="number" step="any" value={th[k] ?? ""} onChange={(e) => setTh({ ...th, [k]: +e.target.value })} />
            <span className="small muted">default {config.threshold_defaults[k]}</span></label>
        ))}
      </section>
      <section className="panel">
        <h4>Mission validation limits</h4>
        {Object.keys(lim).map((k) => (
          <label key={k} className="kv"><span>{LABELS[k] ?? k}</span><input type="number" step="any" value={lim[k]} onChange={(e) => setLim({ ...lim, [k]: +e.target.value })} /></label>
        ))}
        <button className="btn-primary" onClick={save}>Save settings</button>
        <h4>This GCS</h4>
        <div className="kv"><span>Version</span><b>{config.version}</b></div>
        <div className="kv"><span>Data source</span><b>{config.source}</b></div>
        <div className="kv"><span>Vehicle commands</span><b>{config.commands_enabled ? "enabled" : "disabled"}</b></div>
        <div className="kv"><span>Parameter writes</span><b>{config.param_writes_enabled ? "enabled" : "disabled"}</b></div>
        <div className="kv"><span>Camera</span><b>{config.camera_mode}</b></div>
        <div className="kv"><span>Heartbeat timeout</span><b>{config.heartbeat_timeout_s} s</b></div>
        <p className="small muted">Mode, commands, camera and ports are set in GCS/.env on the Pi (see README).</p>
      </section>
    </div>
  );
}
