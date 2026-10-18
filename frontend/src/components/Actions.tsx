import { useState } from "react";
import { api, ApiError, LiveData } from "../api";
import type { Config } from "../types";
import { useConfirm, useToast } from "./Confirm";
import { commandReadiness, useSubsystems } from "./Connections";

const newNonce = () => (crypto as any).randomUUID?.() ?? `${Date.now()}-${Math.random().toString(36).slice(2)}`;

export default function Actions({ live, config }: { live: LiveData; config: Config | null }) {
  const st = live.status;
  const subs = useSubsystems(live);
  const confirm = useConfirm();
  const toast = useToast();
  const [mode, setMode] = useState("LOITER");
  const [alt, setAlt] = useState(5);
  const [servo, setServo] = useState(9);
  const [pwm, setPwm] = useState(1900);
  const [busy, setBusy] = useState(false);
  const enabled = !!config?.commands_enabled;
  const ready = commandReadiness(live, subs);
  const v = st?.vehicle;

  const run = async (body: Record<string, unknown>, opts: { title: string; typed?: string; body?: string; danger?: boolean }) => {
    // Bind the confirmation to what the operator saw: if the backend restarts, the data source changes or the
    // MAVLink link re-opens before they press Confirm, the backend refuses it. Nothing is ever re-sent automatically.
    const guard = { session_id: st?.session_id, link_epoch: st?.link.epoch, nonce: newNonce() };
    const ok = await confirm({ title: opts.title, typed: opts.typed, danger: opts.danger ?? true,
      body: <><p>{opts.body}</p><p className="muted">Source: <b>{st?.source}</b>. Vehicle: {v?.mode ?? "?"}, {v?.armed ? "ARMED" : "disarmed"}. Keep the RC transmitter ready to take over.</p></> });
    if (!ok) return;
    setBusy(true);
    try {
      const r = await api<{ ok: boolean; result: string; message?: string }>("/api/vehicle/command", { body: { ...body, confirm: true, ...guard }, timeoutMs: 15000 });
      toast(r.ok ? "ok" : "err", `${opts.title}: ${r.result}${r.message ? ` (${r.message})` : ""}`);
    } catch (e: any) {
      // No automatic retry of a flight command, ever: the operator decides after checking the vehicle.
      toast("err", e instanceof ApiError && e.status === 0 ? `${opts.title}: not confirmed (${e.message}). Check the vehicle state before trying again.` : e.message);
    } finally {
      setBusy(false);
    }
  };

  const fault = async (kind: string) => {
    try { await api("/api/sim/fault", { body: { kind, seconds: kind === "link_drop" ? 8 : 20 } }); toast("info", `Simulated fault: ${kind}`); }
    catch (e: any) { toast("err", e.message); }
  };

  return (
    <div className="panel actions">
      <h4>Vehicle actions</h4>
      {!enabled && <p className="notice">Commands are disabled (ALLOW_VEHICLE_COMMANDS=false). Telemetry, planning and uploads still work.</p>}
      {enabled && !ready.ok && <p className="notice bad" role="status">{ready.reason}</p>}
      <fieldset disabled={!enabled || !ready.ok || busy}>
        <div className="row wrap gap">
          <button className="btn-danger" onClick={() => run({ action: "arm" }, { title: "Arm motors", typed: "ARM", body: "Motors will spin. Propellers clear? Area clear? ArduPilot pre-arm checks still apply." })}>Arm</button>
          <button onClick={() => run({ action: "disarm" }, { title: "Disarm", body: "ArduPilot refuses disarm in flight (no force-disarm is ever sent)." })}>Disarm</button>
          <button className="btn-warn" onClick={() => run({ action: "rtl" }, { title: "Return to launch", body: "Switch to RTL mode." })}>RTL</button>
          <button className="btn-warn" onClick={() => run({ action: "land" }, { title: "Land here", body: "Switch to LAND mode." })}>Land</button>
          <button onClick={() => run({ action: "brake" }, { title: "Brake", body: "Switch to BRAKE mode (stop and hold)." })}>Brake</button>
        </div>
        <div className="row wrap gap">
          <select value={mode} onChange={(e) => setMode(e.target.value)}>
            {(config?.modes ?? []).map((m) => <option key={m}>{m}</option>)}
          </select>
          <button onClick={() => run({ action: "mode", mode }, { title: `Set mode ${mode}`, body: `Change flight mode to ${mode}.`, danger: false })}>Set mode</button>
        </div>
        <div className="row wrap gap">
          <label className="inline">Takeoff alt <input type="number" min={1} max={config?.limits.max_alt_m ?? 30} value={alt} onChange={(e) => setAlt(+e.target.value)} style={{ width: 60 }} /> m</label>
          <button className="btn-danger" onClick={() => run({ action: "takeoff", alt }, { title: `Takeoff to ${alt} m`, typed: "TAKEOFF", body: "Requires GUIDED mode and an armed vehicle." })}>Takeoff</button>
          <button className="btn-danger" onClick={() => run({ action: "mission_start" }, { title: "Start mission (AUTO)", typed: "START", body: "The uploaded mission will start now. Uploading never starts a mission by itself." })}>Start mission</button>
        </div>
        <div className="row wrap gap">
          <label className="inline">Servo <input type="number" min={1} max={16} value={servo} onChange={(e) => setServo(+e.target.value)} style={{ width: 48 }} /></label>
          <label className="inline">PWM <input type="number" min={800} max={2200} step={50} value={pwm} onChange={(e) => setPwm(+e.target.value)} style={{ width: 70 }} /></label>
          <button onClick={() => run({ action: "servo", servo, pwm }, { title: `Payload servo ${servo} → ${pwm}`, typed: "DROP", body: "Moves the payload release servo. Bench-test the PWM first." })}>Set servo</button>
          <button onClick={() => run({ action: "gripper_release" }, { title: "Gripper release", typed: "DROP", body: "MAV_CMD_DO_GRIPPER release (needs GRIP_ENABLE on the vehicle)." })}>Gripper release</button>
        </div>
      </fieldset>
      {st?.source === "SIMULATED" && (
        <div className="sim-faults">
          <h5>Simulator fault injection</h5>
          <div className="row wrap gap">
            <button onClick={() => fault("link_drop")}>Drop link 8s</button>
            <button onClick={() => fault("gps_loss")}>GPS loss 20s</button>
            <button onClick={() => fault("battery_low")}>Low battery</button>
            <button onClick={() => fault("lossy")}>25% packet loss</button>
            <button onClick={() => fault("clear")}>Clear</button>
          </div>
        </div>
      )}
    </div>
  );
}
