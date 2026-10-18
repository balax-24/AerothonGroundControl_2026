import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError, download, LiveData } from "../api";
import { useConfirm, useToast } from "../components/Confirm";
import MapView, { EditMode } from "../components/MapView";
import type { Config, MissionItem, Plan, Validation } from "../types";
import { emptyPlan } from "../types";

const newItem = (command: number, lat = 0, lon = 0, alt = 10): MissionItem => ({
  command, frame: 3, param1: 0, param2: 0, param3: 0, param4: 0, lat, lon, alt, autocontinue: 1, label: "",
});

export default function PlanPage({ live, config }: { live: LiveData; config: Config | null }) {
  const st = live.status;
  const toast = useToast();
  const confirm = useConfirm();
  const [plan, setPlanRaw] = useState<Plan>(emptyPlan());
  const [history, setHistory] = useState<Plan[]>([]);
  const [mode, setMode] = useState<EditMode>("none");
  const [zone, setZone] = useState(0);
  const [sel, setSel] = useState<number | null>(null);
  const [alt, setAlt] = useState(10);
  const [val, setVal] = useState<Validation | null>(null);
  const [files, setFiles] = useState<{ name: string; mtime: number }[]>([]);
  const [coordText, setCoordText] = useState("");
  const [parts, setParts] = useState({ mission: true, fence: false, rally: false });
  const [vehicle, setVehicle] = useState<any>(null);
  const [tpl, setTpl] = useState({ heading_deg: 0, corridor_start_m: 10, corridor_length_m: 30, delivery_offset_m: 15, payload_servo: 9, release_pwm: 1900 });
  const loaded = useRef(false);
  const commands = config?.commands ?? {};
  const transfer = live.transfer;

  const setPlan = useCallback((next: Plan | ((p: Plan) => Plan)) => {
    setPlanRaw((prev) => {
      const n = typeof next === "function" ? next(prev) : next;
      setHistory((h) => [...h.slice(-49), prev]);
      return n;
    });
  }, []);

  const undo = () => setHistory((h) => { if (!h.length) return h; setPlanRaw(h[h.length - 1]); return h.slice(0, -1); });

  // load working plan + file list
  useEffect(() => {
    api<Plan>("/api/mission/active").then((p) => { setPlanRaw({ ...emptyPlan(), ...p }); loaded.current = true; }).catch(() => (loaded.current = true));
    refreshFiles();
  }, []);
  const refreshFiles = () => api("/api/mission/files").then(setFiles).catch(() => undefined);

  // persist + validate (debounced)
  useEffect(() => {
    if (!loaded.current) return;
    const t = setTimeout(() => {
      api("/api/mission/active", { method: "PUT", body: plan }).catch(() => undefined);
      api<Validation>("/api/mission/validate", { body: plan }).then(setVal).catch(() => undefined);
    }, 400);
    return () => clearTimeout(t);
  }, [plan]);

  // keyboard undo
  useEffect(() => {
    const h = (e: KeyboardEvent) => { if ((e.ctrlKey || e.metaKey) && e.key === "z" && (e.target as HTMLElement).tagName !== "INPUT") { e.preventDefault(); undo(); } };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, []);

  // when a transfer finishes, refresh the "on vehicle" copy
  useEffect(() => {
    if (transfer && transfer.state !== "running") api("/api/vehicle/transfer").then(setVehicle).catch(() => undefined);
  }, [transfer?.state]);

  const onMapClick = (lat: number, lon: number) => {
    if (mode === "waypoint") {
      setPlan((p) => {
        const items = [...p.items];
        const at = sel !== null ? sel + 1 : items.length;
        items.splice(at, 0, newItem(16, lat, lon, alt));
        setSel(at);
        return { ...p, items };
      });
    } else if (mode === "fence") {
      setPlan((p) => ({ ...p, fence: { ...p.fence, inclusion: [...p.fence.inclusion, [lat, lon]] } }));
    } else if (mode === "zone") {
      setPlan((p) => {
        const ex = [...p.fence.exclusions];
        if (!ex[zone]) ex[zone] = { name: `Red zone ${zone + 1}`, points: [] };
        ex[zone] = { ...ex[zone], points: [...ex[zone].points, [lat, lon]] };
        return { ...p, fence: { ...p.fence, exclusions: ex } };
      });
    } else if (mode === "home") {
      setPlan((p) => ({ ...p, home: [lat, lon, 0] }));
      setMode("none");
    } else if (mode === "rally") {
      setPlan((p) => ({ ...p, rally: [...p.rally, { lat, lon, alt }] }));
    }
  };

  const updateItem = (i: number, patch: Partial<MissionItem>) => setPlan((p) => ({ ...p, items: p.items.map((it, j) => (j === i ? { ...it, ...patch } : it)) }));
  const moveItem = (i: number, d: number) => setPlan((p) => {
    const j = i + d;
    if (j < 0 || j >= p.items.length) return p;
    const items = [...p.items];
    [items[i], items[j]] = [items[j], items[i]];
    setSel(j);
    return { ...p, items };
  });
  const delItem = (i: number) => { setPlan((p) => ({ ...p, items: p.items.filter((_, j) => j !== i) })); setSel(null); };
  const insert = (command: number) => setPlan((p) => {
    const items = [...p.items];
    const at = sel !== null ? sel + 1 : items.length;
    const ref = items[at - 1];
    const it = newItem(command, commands[command]?.position ? ref?.lat ?? 0 : 0, commands[command]?.position ? ref?.lon ?? 0 : 0, command === 22 ? 5 : alt);
    if (command === 183) { it.param1 = tpl.payload_servo; it.param2 = tpl.release_pwm; }
    if (command === 112 || command === 19) it.param1 = 3;
    if (command === 178) { it.param1 = 1; it.param2 = 3; }
    items.splice(at, 0, it);
    setSel(at);
    return { ...p, items };
  });

  const applyCoords = async (target: "fence" | "zone") => {
    try {
      const r = await api<{ points: number[][] }>("/api/mission/parse-coordinates", { body: { text: coordText } });
      if (r.points.length < 3) { toast("err", `Need at least 3 points, got ${r.points.length}`); return; }
      setPlan((p) => {
        if (target === "fence") return { ...p, fence: { ...p.fence, inclusion: r.points } };
        const ex = [...p.fence.exclusions, { name: `Red zone ${p.fence.exclusions.length + 1}`, points: r.points }];
        return { ...p, fence: { ...p.fence, exclusions: ex } };
      });
      toast("ok", `Applied ${r.points.length} points`);
    } catch (e: any) { toast("err", e.message); }
  };

  const genTemplate = async () => {
    const v = st?.vehicle;
    const home = plan.home ?? (v?.home_lat != null ? [v.home_lat, v.home_lon!] : v?.lat != null ? [v.lat, v.lon!] : null);
    if (!home) { toast("err", "Set a home point first (Home tool, or wait for vehicle position)"); return; }
    if (plan.items.length && !(await confirm({ title: "Replace current mission items?", body: "The Mission 2 skeleton replaces the item list. Fence and zones are kept.", danger: false }))) return;
    try {
      const p = await api<Plan>("/api/mission/template/skyscan", { body: { home, ...tpl } });
      setPlan((cur) => ({ ...p, fence: cur.fence, rally: cur.rally }));
      toast("ok", "Mission 2 skeleton created: move each waypoint to surveyed positions");
    } catch (e: any) { toast("err", e.message); }
  };

  const save = async () => {
    try { await api("/api/mission/files", { body: { name: plan.name, plan } }); toast("ok", `Saved ${plan.name}`); refreshFiles(); }
    catch (e: any) { toast("err", e.message); }
  };
  const load = async (name: string) => {
    try { const p = await api<Plan>(`/api/mission/files/${encodeURIComponent(name)}`); setPlan({ ...emptyPlan(), ...p }); toast("ok", `Loaded ${name}`); }
    catch (e: any) { toast("err", e.message); }
  };
  const del = async (name: string) => {
    if (!(await confirm({ title: `Delete ${name}?`, danger: true }))) return;
    await api(`/api/mission/files/${encodeURIComponent(name)}`, { method: "DELETE" }).catch((e) => toast("err", e.message));
    refreshFiles();
  };
  const importFile = async (f: File) => {
    try { const p = await api<Plan>("/api/mission/import", { body: { filename: f.name, text: await f.text() } }); setPlan({ ...emptyPlan(), ...p }); toast("ok", `Imported ${f.name}`); }
    catch (e: any) { toast("err", e.message); }
  };

  const upload = async () => {
    const sel = Object.entries(parts).filter(([, v]) => v).map(([k]) => k);
    if (!sel.length) return;
    const v = val;
    const armed = !!st?.vehicle.armed;
    const ok = await confirm({
      title: `Upload ${sel.join(" + ")} to vehicle`, typed: armed ? "UPLOAD" : undefined, danger: armed,
      body: (
        <div>
          {v && sel.includes("mission") && <ul className="summary">
            <li>{v.summary.items} items, {v.summary.distance_m} m, about {Math.round(v.summary.est_time_s)} s</li>
            <li>Max altitude {v.summary.max_alt_m} m · commands: {v.summary.commands.join(", ")}</li>
            {v.warnings.map((w) => <li key={w} className="warn">{w}</li>)}
          </ul>}
          {sel.includes("fence") && <p>Fence: {plan.fence.inclusion.length} vertices, {plan.fence.exclusions.length} restricted zones. Check FENCE_ENABLE / FENCE_TYPE on the Preflight page.</p>}
          <p>Uploading does <b>not</b> start the mission. Success is shown only after the vehicle acknowledges.</p>
          {armed && <p className="bad">The vehicle is ARMED.</p>}
          <p className="muted">Source: {st?.source}</p>
        </div>
      ),
    });
    if (!ok) return;
    try { await api("/api/vehicle/upload", { body: { plan, parts: sel, confirm: true, armed_ack: armed } }); }
    catch (e: any) {
      const d = (e as ApiError).detail as any;
      toast("err", d?.errors ? `${d.message}: ${d.errors.join("; ")}` : e.message);
    }
  };
  const vehicleOp = async (op: "download" | "clear", part: string) => {
    if (op === "clear" && !(await confirm({ title: `Clear ${part} on vehicle?`, danger: true }))) return;
    try { await api(`/api/vehicle/${op}`, { body: { part, confirm: true } }); } catch (e: any) { toast("err", e.message); }
  };
  const useDownloaded = () => {
    if (!vehicle) return;
    setPlan((p) => ({
      ...p,
      ...(vehicle.mission ? { items: vehicle.mission.items, home: vehicle.mission.home } : {}),
      ...(vehicle.fence ? { fence: vehicle.fence } : {}),
      ...(vehicle.rally ? { rally: vehicle.rally } : {}),
    }));
    toast("ok", "Loaded the vehicle's copy into the editor");
  };

  const selItem = sel !== null ? plan.items[sel] : null;
  const pct = transfer && transfer.total ? Math.round((100 * transfer.progress) / transfer.total) : 0;

  return (
    <div className="plan">
      <div className="plan-map">
        <MapView status={st} plan={plan} vehiclePlan={vehicle?.mission} editMode={mode} activeZone={zone} selected={sel}
          onSelect={setSel} onMapClick={onMapClick}
          onMoveItem={(i, lat, lon) => updateItem(i, { lat, lon })}
          onMoveVertex={(kind, z, i, lat, lon) => setPlan((p) => {
            if (kind === "fence") return { ...p, fence: { ...p.fence, inclusion: p.fence.inclusion.map((x, j) => (j === i ? [lat, lon] : x)) } };
            const ex = p.fence.exclusions.map((zz, k) => (k === z ? { ...zz, points: zz.points.map((x, j) => (j === i ? [lat, lon] : x)) } : zz));
            return { ...p, fence: { ...p.fence, exclusions: ex } };
          })} />
      </div>
      <aside className="plan-side">
        <div className="panel">
          <div className="row wrap gap">
            <input value={plan.name} onChange={(e) => setPlan((p) => ({ ...p, name: e.target.value }))} title="Mission name" style={{ width: 140 }} />
            <label className="inline">Default alt <input type="number" value={alt} min={1} onChange={(e) => setAlt(+e.target.value)} style={{ width: 55 }} /> m</label>
            <label className="inline">Speed <input type="number" value={plan.cruise_speed} min={0.5} step={0.5} onChange={(e) => setPlan((p) => ({ ...p, cruise_speed: +e.target.value }))} style={{ width: 50 }} /> m/s</label>
            <button onClick={undo} disabled={!history.length} title="Ctrl+Z">Undo</button>
          </div>
          <div className="row wrap gap tools">
            {(["none", "waypoint", "fence", "zone", "home", "rally"] as EditMode[]).map((m) => (
              <button key={m} className={mode === m ? "on" : ""} onClick={() => setMode(m)}>
                {{ none: "Select", waypoint: "+ Waypoints", fence: "Geofence", zone: "Red zones", home: "Set home", rally: "Rally" }[m]}
              </button>
            ))}
          </div>
          {mode === "zone" && (
            <div className="row wrap gap">
              <span>Editing zone</span>
              <select value={zone} onChange={(e) => setZone(+e.target.value)}>
                {plan.fence.exclusions.map((z, i) => <option key={i} value={i}>{z.name}</option>)}
                <option value={plan.fence.exclusions.length}>+ New zone</option>
              </select>
            </div>
          )}
        </div>

        <div className="panel">
          <h4>Mission items <span className="muted">({plan.items.length})</span></h4>
          <div className="row wrap gap small-btns">
            {[22, 16, 19, 183, 211, 112, 178, 115, 21, 20].map((c) => <button key={c} onClick={() => insert(c)} title={commands[c]?.name}>+{commands[c]?.name ?? c}</button>)}
          </div>
          <div className="items">
            <table>
              <thead><tr><th>#</th><th>Command</th><th>Alt</th><th>Hold/P1</th><th>Note</th><th /></tr></thead>
              <tbody>
                {plan.items.map((it, i) => (
                  <tr key={i} className={sel === i ? "sel" : ""} onClick={() => setSel(i)}>
                    <td>{i + 1}</td>
                    <td>
                      <select value={it.command} onChange={(e) => updateItem(i, { command: +e.target.value })}>
                        {Object.entries(commands).map(([k, c]) => <option key={k} value={k}>{c.name}</option>)}
                      </select>
                    </td>
                    <td><input type="number" value={it.alt} step={0.5} onChange={(e) => updateItem(i, { alt: +e.target.value })} style={{ width: 52 }} /></td>
                    <td><input type="number" value={it.param1} onChange={(e) => updateItem(i, { param1: +e.target.value })} style={{ width: 52 }} /></td>
                    <td><input value={it.label} onChange={(e) => updateItem(i, { label: e.target.value })} style={{ width: 120 }} /></td>
                    <td className="nowrap">
                      <button onClick={(e) => { e.stopPropagation(); moveItem(i, -1); }}>↑</button>
                      <button onClick={(e) => { e.stopPropagation(); moveItem(i, 1); }}>↓</button>
                      <button onClick={(e) => { e.stopPropagation(); delItem(i); }}>✕</button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {selItem && sel !== null && (
            <div className="item-detail">
              <b>Item {sel + 1}: {commands[selItem.command]?.name}</b>
              <div className="grid4">
                {["param1", "param2", "param3", "param4"].map((k, j) => (
                  <label key={k}>{commands[selItem.command]?.params[j] || k}
                    <input type="number" value={(selItem as any)[k]} onChange={(e) => updateItem(sel, { [k]: +e.target.value } as any)} /></label>
                ))}
                <label>Latitude<input type="number" step={0.000001} value={selItem.lat} onChange={(e) => updateItem(sel, { lat: +e.target.value })} /></label>
                <label>Longitude<input type="number" step={0.000001} value={selItem.lon} onChange={(e) => updateItem(sel, { lon: +e.target.value })} /></label>
                <label>Altitude (m)<input type="number" value={selItem.alt} onChange={(e) => updateItem(sel, { alt: +e.target.value })} /></label>
                <label>Frame
                  <select value={selItem.frame} onChange={(e) => updateItem(sel, { frame: +e.target.value })}>
                    <option value={3}>Relative to home</option><option value={0}>Absolute (MSL)</option><option value={10}>Terrain</option><option value={2}>Mission (no position)</option>
                  </select></label>
              </div>
            </div>
          )}
        </div>

        <div className="panel">
          <h4>Validation</h4>
          {!val ? <p className="muted">Validating…</p> : (
            <>
              <p className={val.ok ? "ok-text" : "bad"}>{val.ok ? "Plan is valid" : `${val.errors.length} error(s): upload blocked`}</p>
              <ul className="msgs">
                {val.errors.map((e) => <li key={e} className="bad">{e}</li>)}
                {val.warnings.map((w) => <li key={w} className="warn">{w}</li>)}
              </ul>
              <p className="small muted">{val.summary.items} items · {val.summary.distance_m} m · ~{Math.round(val.summary.est_time_s)} s · max {val.summary.max_alt_m} m ·
                fence {String(val.summary.fence_vertices)} pts · {String(val.summary.restricted_zones)} red zones</p>
            </>
          )}
        </div>

        <div className="panel">
          <h4>Vehicle</h4>
          <div className="row wrap gap">
            {(["mission", "fence", "rally"] as const).map((k) => (
              <label key={k} className="inline"><input type="checkbox" checked={parts[k]} onChange={(e) => setParts((p) => ({ ...p, [k]: e.target.checked }))} /> {k}</label>
            ))}
            <button className="btn-primary" disabled={transfer?.state === "running" || (parts.mission && val !== null && !val.ok)} onClick={upload}>Upload…</button>
          </div>
          <div className="row wrap gap">
            {(["mission", "fence", "rally"] as const).map((k) => <button key={k} onClick={() => vehicleOp("download", k)}>Download {k}</button>)}
            <button onClick={useDownloaded} disabled={!vehicle || (!vehicle.mission && !vehicle.fence)}>Use vehicle copy</button>
          </div>
          <div className="row wrap gap">
            {(["mission", "fence"] as const).map((k) => <button key={k} className="btn-warn" onClick={() => vehicleOp("clear", k)}>Clear {k} on vehicle</button>)}
          </div>
          {transfer && transfer.state !== "idle" && (
            <div className={`transfer ${transfer.state}`}>
              <div className="row gap"><b>{transfer.op} {transfer.mission_type}</b><span>{transfer.state.toUpperCase()}</span>
                {transfer.state === "running" && <button onClick={() => api("/api/vehicle/transfer/cancel", { body: {} })}>Cancel</button>}</div>
              <div className="bar"><i style={{ width: `${transfer.state === "success" ? 100 : pct}%` }} /></div>
              <div className="small">{transfer.message}{transfer.retries ? ` · ${transfer.retries} retries` : ""}</div>
            </div>
          )}
          {vehicle?.mission && <p className="small muted">On vehicle: {vehicle.mission.items.length} mission items (purple dashed line).</p>}
        </div>

        <div className="panel">
          <h4>Geofence and red zones</h4>
          <p className="small muted">The rulebook says fence coordinates are given at Phase 2. Paste them (one "lat, lon" per line, decimal or DMS) or click them on the map.</p>
          <textarea rows={3} value={coordText} onChange={(e) => setCoordText(e.target.value)} placeholder={"12.971600, 77.594600\n12.971900, 77.595100\n…"} />
          <div className="row wrap gap">
            <button onClick={() => applyCoords("fence")}>Set as geofence</button>
            <button onClick={() => applyCoords("zone")}>Add as red zone</button>
            <button onClick={() => setPlan((p) => ({ ...p, fence: { ...p.fence, inclusion: [] } }))}>Clear fence</button>
          </div>
          <p className="small">Geofence: {plan.fence.inclusion.length} vertices</p>
          {plan.fence.exclusions.map((z, i) => (
            <div key={i} className="row gap">
              <input value={z.name} onChange={(e) => setPlan((p) => ({ ...p, fence: { ...p.fence, exclusions: p.fence.exclusions.map((x, j) => (j === i ? { ...x, name: e.target.value } : x)) } }))} />
              <span className="small">{z.points.length} pts</span>
              <button onClick={() => setPlan((p) => ({ ...p, fence: { ...p.fence, exclusions: p.fence.exclusions.filter((_, j) => j !== i) } }))}>✕</button>
            </div>
          ))}
          {plan.rally.length > 0 && <div className="row gap"><span className="small">{plan.rally.length} rally points</span><button onClick={() => setPlan((p) => ({ ...p, rally: [] }))}>Clear rally</button></div>}
        </div>

        <div className="panel">
          <h4>Mission 2 (SkyScan) skeleton</h4>
          <p className="small muted">Builds the rulebook altitude profile (take off 5 m, QR scan, corridor at 3 m, delivery scan at 10 m, drop at 5 m, return, land) along a heading from home. Positions are placeholders.</p>
          <div className="grid3">
            <label>Heading °<input type="number" value={tpl.heading_deg} onChange={(e) => setTpl({ ...tpl, heading_deg: +e.target.value })} /></label>
            <label>Corridor start m<input type="number" value={tpl.corridor_start_m} onChange={(e) => setTpl({ ...tpl, corridor_start_m: +e.target.value })} /></label>
            <label>Corridor length m<input type="number" value={tpl.corridor_length_m} onChange={(e) => setTpl({ ...tpl, corridor_length_m: +e.target.value })} /></label>
            <label>Delivery offset m<input type="number" value={tpl.delivery_offset_m} onChange={(e) => setTpl({ ...tpl, delivery_offset_m: +e.target.value })} /></label>
            <label>Payload servo<input type="number" value={tpl.payload_servo} onChange={(e) => setTpl({ ...tpl, payload_servo: +e.target.value })} /></label>
            <label>Release PWM<input type="number" value={tpl.release_pwm} onChange={(e) => setTpl({ ...tpl, release_pwm: +e.target.value })} /></label>
          </div>
          <button onClick={genTemplate}>Generate skeleton</button>
        </div>

        <div className="panel">
          <h4>Files</h4>
          <div className="row wrap gap">
            <button onClick={save}>Save on GCS</button>
            <button onClick={() => download("/api/mission/export?fmt=json", plan)}>Export JSON</button>
            <button onClick={() => download("/api/mission/export?fmt=waypoints", plan)} title="Mission Planner / QGC format">Export .waypoints</button>
            <label className="file-btn">Import…<input type="file" accept=".json,.waypoints,.txt,.mission" onChange={(e) => e.target.files?.[0] && importFile(e.target.files[0])} /></label>
            <button onClick={async () => { if (await confirm({ title: "Start a new empty plan?", danger: false })) setPlan(emptyPlan()); }}>New</button>
          </div>
          <ul className="files">
            {files.map((f) => (
              <li key={f.name}><button className="link" onClick={() => load(f.name)}>{f.name}</button>
                <span className="small muted">{new Date(f.mtime * 1000).toLocaleString()}</span>
                <button onClick={() => del(f.name)}>✕</button></li>
            ))}
          </ul>
        </div>
      </aside>
    </div>
  );
}
