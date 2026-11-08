import { useEffect, useState } from "react";
import { api, LiveData, useNow, wsRetrySettings } from "../api";
import { useToast } from "../notify";
import type { Config, Subsystem } from "../types";
import { useConfirm } from "./Confirm";
import { ago, retrySubsystem, useSubsystems } from "./Connections";

const HOST_RE = /^(?=.{1,253}$)([A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)(\.[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*\.?$/;
const IPV4_RE = /^(25[0-5]|2[0-4]\d|1?\d?\d)(\.(25[0-5]|2[0-4]\d|1?\d?\d)){3}$/;

export function validHost(v: string): string | null {
  const s = v.trim();
  if (!s) return "Enter the Pi hostname or IP address";
  if (/^[0-9.]+$/.test(s)) return IPV4_RE.test(s) ? null : "Not a valid IPv4 address";
  if (s.includes(":")) return /^[0-9a-fA-F:]+$/.test(s.replace(/^\[|\]$/g, "")) ? null : "Not a valid IPv6 address";
  return HOST_RE.test(s) ? null : "Not a valid hostname";
}
const validPort = (p: number) => Number.isInteger(p) && p >= 1 && p <= 65535;

/** Connection status + settings. Works with or without the backend (it never blanks the page). */
export default function ConnectionPanel({ live, config, reload }: { live: LiveData; config: Config | null; reload: () => void }) {
  const subs = useSubsystems(live);
  const now = useNow(1000);
  const toast = useToast();
  const confirm = useConfirm();
  const [busy, setBusy] = useState<Record<string, boolean>>({});
  const [last, setLast] = useState<Record<string, string>>({});
  const conn = config?.connection;
  const [host, setHost] = useState("");
  const [sshPort, setSshPort] = useState(22);
  const [gcsPort, setGcsPort] = useState(8000);
  const [test, setTest] = useState<any>(null);
  const [testing, setTesting] = useState(false);
  const [wsr, setWsr] = useState(wsRetrySettings());
  useEffect(() => { if (conn) { setHost(conn.pi_host || ""); setSshPort(conn.pi_ssh_port); setGcsPort(conn.pi_gcs_port); } }, [conn?.pi_host, conn?.pi_ssh_port, conn?.pi_gcs_port]);

  const hostErr = host ? validHost(host) : null;
  const portsOk = validPort(sshPort) && validPort(gcsPort);
  const backendUp = subs.find((s) => s.name === "backend")?.state === "CONNECTED";

  const retry = async (s: Subsystem) => {
    setBusy((b) => ({ ...b, [s.name]: true }));
    try {
      const r = await retrySubsystem(s.name, live);
      setLast((l) => ({ ...l, [s.name]: `${r.ok ? "OK" : "Failed"} at ${new Date().toLocaleTimeString()}: ${r.message}` }));
    } finally { setBusy((b) => ({ ...b, [s.name]: false })); }
  };

  const testPi = async () => {
    if (hostErr || !portsOk) return;
    setTesting(true);
    setTest(null);
    try { setTest(await api("/api/connections/test", { body: { pi_host: host.trim(), pi_ssh_port: sshPort, pi_gcs_port: gcsPort }, timeoutMs: 30000 })); }
    catch (e: any) { setTest({ error: e.message }); }
    finally { setTesting(false); }
  };
  const savePi = async () => {
    if ((host && hostErr) || !portsOk) return;
    try {
      await api("/api/connections/settings", { method: "PUT", body: { pi_host: host.trim(), pi_ssh_port: sshPort, pi_gcs_port: gcsPort } });
      toast("ok", "Pi connection settings saved; checking now");
      reload();
    } catch (e: any) { toast("err", e.message); }
  };

  const copyDiagnostics = async () => {
    let text = "";
    try { text = await api<string>("/api/diagnostics", { timeoutMs: 8000 }); }
    catch (e: any) { text = `Backend diagnostics unavailable: ${e.message}\n`; }
    text += "\nBrowser view:\n" + subs.map((s) => `  ${s.label.padEnd(28)} ${s.state.padEnd(12)} ${s.detail}${s.stale ? " [last known]" : ""}`).join("\n");
    text += `\n  page ${location.host} | websocket ${live.ws} | attempts ${live.info.attempts} | last error ${live.info.lastError || "-"}`;
    text += `\n  ${navigator.userAgent}\n`;
    try { await navigator.clipboard.writeText(text); toast("ok", "Diagnostics copied to the clipboard"); }
    catch {
      const ta = document.createElement("textarea");
      ta.value = text; document.body.appendChild(ta); ta.select();
      const ok = document.execCommand("copy"); ta.remove();
      toast(ok ? "ok" : "err", ok ? "Diagnostics copied to the clipboard" : "Copy blocked by the browser");
    }
  };

  const switchMode = async (mode: "sim" | "offline") => {
    const ok = await confirm({ title: mode === "sim" ? "Switch to SIMULATED data?" : "Stop the simulator?", typed: mode === "sim" ? "SIM" : undefined,
      danger: false, body: mode === "sim"
        ? <p>The built-in simulator starts. Everything is labelled <b>SIMULATED</b> and it never talks to the real flight controller.</p>
        : <p>Back to OFFLINE mode: planning, saved missions and logs only.</p> });
    if (!ok) return;
    try { await api("/api/mode", { body: { mode, confirm: true } }); toast("ok", mode === "sim" ? "Simulator started" : "Back to OFFLINE mode"); reload(); }
    catch (e: any) { toast("err", e.message); }
  };

  const saveWs = () => {
    const v = { base: Math.min(Math.max(wsr.base, 0.2), 30), max: Math.min(Math.max(wsr.max, 1), 300) };
    try { localStorage.setItem("gcs_ws_retry", JSON.stringify(v)); toast("ok", "Browser retry settings saved"); } catch { toast("err", "Browser storage unavailable"); }
  };

  const ts = (s: Subsystem, t: number | null) => (t ? ago(s.local ? t : t * 1000, now) : "never");

  return (
    <section className="panel conn-panel" id="connections">
      <h4>Connections</h4>
      <p className="small muted">Each part is checked on its own. A failure in one never stops the others. Retry runs a real connection attempt and shows its result. Retrying never sends a vehicle command.</p>
      <div className="conn-table" role="table" aria-label="Connection states">
        {subs.map((s) => (
          <div key={s.name} className={`conn-row st-${s.state}${!s.enabled ? " is-off" : ""}`} role="row">
            <div role="cell" className="conn-name"><i className="dot" aria-hidden="true" />{s.label}</div>
            <div role="cell"><span className={`badge st-${s.state}`}>{!s.enabled ? "NOT MONITORED" : s.state}</span>{s.stale && <span className="small muted"> last known</span>}</div>
            <div role="cell" className="conn-detail">
              {s.detail}
              <div className="small muted">
                Last OK {ts(s, s.last_ok)}{s.last_data ? ` · last data ${ts(s, s.last_data)}` : ""}
                {s.failures ? ` · ${s.failures} failed attempt${s.failures > 1 ? "s" : ""}` : ""}
                {s.next_retry_in != null && s.enabled && !["CONNECTED", "SIMULATED"].includes(s.state) ? ` · next automatic retry in ${s.next_retry_in.toFixed(0)} s` : ""}
              </div>
              {last[s.name] && <div className="small">{last[s.name]}</div>}
            </div>
            <div role="cell">
              <button disabled={!s.enabled || busy[s.name] || (!s.local && !backendUp)} aria-busy={!!busy[s.name]} onClick={() => retry(s)}
                title={!s.local && !backendUp ? "Reconnect to the backend first" : "Run one connection attempt now"}>
                {busy[s.name] ? <><span className="spinner" aria-hidden="true" /> Testing…</> : s.name === "backend" ? "Reconnect" : "Retry"}
              </button>
            </div>
          </div>
        ))}
      </div>

      <div className="conn-grid">
        <div>
          <h5>Raspberry Pi</h5>
          <label className="kv"><span>Pi hostname or IP</span>
            <input value={host} onChange={(e) => setHost(e.target.value)} placeholder="ignite.local or 192.168.x.x" aria-invalid={!!hostErr} spellCheck={false} /></label>
          {hostErr && <div className="small bad">{hostErr}</div>}
          <label className="kv"><span>SSH port</span><input type="number" min={1} max={65535} value={sshPort} onChange={(e) => setSshPort(+e.target.value)} /></label>
          <label className="kv"><span>Pi GCS port</span><input type="number" min={1} max={65535} value={gcsPort} onChange={(e) => setGcsPort(+e.target.value)} /></label>
          <div className="row wrap gap">
            <button onClick={testPi} disabled={!backendUp || !host || !!hostErr || !portsOk || testing} aria-busy={testing}>
              {testing ? <><span className="spinner" aria-hidden="true" /> Testing…</> : "Test connection"}</button>
            <button className="btn-primary" onClick={savePi} disabled={!backendUp || (!!host && !!hostErr) || !portsOk}>Save</button>
          </div>
          <p className="small muted">Test checks name lookup, the SSH port (server banner only, no login) and the Pi GCS health page, without saving. Leave the host empty to stop monitoring the Pi.
            {config?.role === "pi" && " This backend runs on the Pi itself."}</p>
          {test && (test.error ? <p className="small bad">{test.error}</p> : (
            <div className="small">
              <div className={test.pi_ssh.ok ? "ok-text" : "bad"}>SSH: {test.pi_ssh.state} · {test.pi_ssh.detail}</div>
              <div className={test.pi_service.ok ? "ok-text" : "bad"}>GCS service: {test.pi_service.state} · {test.pi_service.detail}</div>
              {test.pi_service.ok && test.pi_service.info?.url && <div>Pi GCS address: <code>{test.pi_service.info.url}</code> (open it with scripts\Open-GCS.cmd, which holds the token)</div>}
            </div>
          ))}
        </div>
        <div>
          <h5>This GCS</h5>
          <div className="kv"><span>Backend address</span><code>{location.origin}</code></div>
          <div className="kv"><span>Runs on</span><b>{config ? (config.role === "pi" ? "Raspberry Pi" : "this laptop") : "?"}</b></div>
          <div className="kv"><span>Data source</span><b className={`src-text src-${live.status?.source ?? ""}`}>{live.status?.source ?? config?.source ?? "unknown"}</b></div>
          <div className="kv"><span>MAVLink</span><span>{conn ? `${conn.mavlink_connection}${conn.mavlink_port ? ` → ${conn.mavlink_port}` : ""} @ ${conn.mavlink_baud}` : "?"}</span></div>
          <div className="kv"><span>Camera</span><span>{conn ? (conn.camera_mode === "builtin" ? `${conn.camera_source} → ${conn.camera_stream_path}` : `${conn.camera_mode}${conn.camera_off_reason ? ` (${conn.camera_off_reason})` : ""}`) : "?"}</span></div>
          {conn?.gimbal && <div className="kv"><span>Gimbal SDK</span><span>{conn.gimbal}</span></div>}
          <div className="kv"><span>Backend retry</span><span>{conn ? `${conn.retry_base_s}–${conn.retry_max_s} s backoff with jitter (RETRY_BASE_S / RETRY_MAX_S in .env)` : "?"}</span></div>
          <label className="kv"><span>Browser retry start (s)</span><input type="number" step="0.1" min={0.2} max={30} value={wsr.base} onChange={(e) => setWsr({ ...wsr, base: +e.target.value })} /></label>
          <label className="kv"><span>Browser retry max (s)</span><input type="number" min={1} max={300} value={wsr.max} onChange={(e) => setWsr({ ...wsr, max: +e.target.value })} /></label>
          <div className="row wrap gap">
            <button onClick={saveWs}>Save browser retry</button>
            <button onClick={copyDiagnostics}>Copy diagnostics</button>
          </div>
          {config?.mode_switch_allowed && (
            <div className="row wrap gap" style={{ marginTop: 8 }}>
              {config.mode === "offline" || live.status?.source === "OFFLINE"
                ? <button className="btn-warn" onClick={() => switchMode("sim")}>Switch to simulator…</button>
                : <button onClick={() => switchMode("offline")}>Stop simulator (OFFLINE)</button>}
            </div>
          )}
          <p className="small muted">No passwords, SSH keys or tokens are shown or stored here.</p>
        </div>
      </div>
    </section>
  );
}
