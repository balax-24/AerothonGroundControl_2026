import { useEffect, useState } from "react";
import { api, LiveData } from "../api";
import Actions from "../components/Actions";
import CameraPanel from "../components/CameraPanel";
import MapView from "../components/MapView";
import { Hud, TelemetryGrid } from "../components/Telemetry";
import type { Config, Plan } from "../types";

export default function FlyPage({ live, config }: { live: LiveData; config: Config | null }) {
  const st = live.status;
  const [plan, setPlan] = useState<Plan | null>(null);
  const [vehiclePlan, setVehiclePlan] = useState<{ items: Plan["items"] } | null>(null);
  const [dets, setDets] = useState<any[]>([]);

  useEffect(() => {
    api<Plan>("/api/mission/active").then(setPlan).catch(() => undefined);
    const load = () => {
      api<any>("/api/vehicle/transfer").then((t) => setVehiclePlan(t.mission ?? null)).catch(() => undefined);
      api<any[]>("/api/detections").then(setDets).catch(() => undefined);
    };
    load();
    const t = window.setInterval(load, 5000);
    return () => window.clearInterval(t);
  }, []);

  return (
    <div className="fly">
      <div className="fly-map">
        <MapView status={st} plan={plan} vehiclePlan={vehiclePlan} detections={dets} />
      </div>
      <aside className="fly-side">
        <CameraPanel st={st} />
        <div className="panel row gap hud-row">
          <Hud st={st} />
          <div className="bigstats">
            <div><span className="lbl">ALT</span><b>{st?.vehicle.alt_rel?.toFixed(1) ?? "—"}</b><small>m</small></div>
            <div><span className="lbl">SPD</span><b>{st?.vehicle.groundspeed?.toFixed(1) ?? "—"}</b><small>m/s</small></div>
            <div><span className="lbl">MODE</span><b className="mode">{st?.vehicle.mode ?? "—"}</b></div>
          </div>
        </div>
        <div className="panel"><TelemetryGrid st={st} /></div>
        <Actions live={live} config={config} />
        <div className="panel events-mini">
          <h4>Recent events</h4>
          {live.events.slice(-8).reverse().map((e) => (
            <div key={e.id} className={`ev ${e.severity}`}><span>{new Date(e.ts * 1000).toLocaleTimeString()}</span> {e.message}</div>
          ))}
        </div>
      </aside>
    </div>
  );
}
