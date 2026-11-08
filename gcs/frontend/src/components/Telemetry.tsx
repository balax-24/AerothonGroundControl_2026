import { fmt } from "../api";
import type { Status } from "../types";

export function Hud({ st }: { st: Status | null }) {
  const v = st?.vehicle;
  const roll = v?.roll ?? 0;
  const pitch = v?.pitch ?? 0;
  const stale = !st || st.fresh.attitude_age === null || st.fresh.attitude_age > 2;
  const off = Math.max(-40, Math.min(40, pitch)) * 1.5;
  return (
    <div className={`hud ${stale ? "stale" : ""}`}>
      <svg viewBox="-100 -100 200 200">
        <defs><clipPath id="hc"><circle r="96" /></clipPath></defs>
        <g clipPath="url(#hc)">
          <g transform={`rotate(${-roll}) translate(0 ${off})`}>
            <rect x="-300" y="-300" width="600" height="300" fill="#2563eb" />
            <rect x="-300" y="0" width="600" height="300" fill="#92400e" />
            <line x1="-300" x2="300" y1="0" y2="0" stroke="#fff" strokeWidth="2" />
            {[-20, -10, 10, 20].map((p) => (
              <g key={p}><line x1="-20" x2="20" y1={-p * 1.5} y2={-p * 1.5} stroke="#fff" strokeWidth="1.5" />
                <text x="26" y={-p * 1.5 + 4} fill="#fff" fontSize="10">{p}</text></g>
            ))}
          </g>
        </g>
        <circle r="96" fill="none" stroke="#334155" strokeWidth="4" />
        <path d="M-50 0 H-15 L0 10 L15 0 H50" fill="none" stroke="#facc15" strokeWidth="4" />
        <text x="0" y="-78" textAnchor="middle" fill="#fff" fontSize="14" fontWeight="700">{v?.heading != null ? `${Math.round(v.heading)}°` : "—"}</text>
        <text x="-90" y="85" fill="#fff" fontSize="11">R {fmt(v?.roll, 0)}</text>
        <text x="55" y="85" fill="#fff" fontSize="11">P {fmt(v?.pitch, 0)}</text>
        {stale && <text x="0" y="40" textAnchor="middle" fill="#fca5a5" fontSize="16" fontWeight="700">NO ATTITUDE</text>}
      </svg>
    </div>
  );
}

function Cell({ label, value, unit, cls }: { label: string; value: string; unit?: string; cls?: string }) {
  return (
    <div className={`cell ${cls ?? ""}`}>
      <span className="lbl">{label}</span>
      <span className="val">{value}<small>{unit}</small></span>
    </div>
  );
}

export function TelemetryGrid({ st }: { st: Status | null }) {
  const v = st?.vehicle;
  const f = st?.fresh;
  const posCls = f?.position_valid ? "" : "stale";
  const bat = v?.battery_pct;
  return (
    <div className="tgrid">
      <Cell label="Alt (rel home)" value={fmt(v?.alt_rel, 1)} unit=" m" cls={posCls} />
      <Cell label="Alt (MSL)" value={fmt(v?.alt_msl, 1)} unit=" m" cls={posCls} />
      <Cell label="Ground speed" value={fmt(v?.groundspeed, 1)} unit=" m/s" />
      <Cell label="Climb" value={fmt(v?.climb, 1)} unit=" m/s" />
      <Cell label="Heading" value={fmt(v?.heading, 0)} unit="°" />
      <Cell label="Throttle" value={v?.throttle != null ? String(v.throttle) : "—"} unit="%" />
      <Cell label="Battery" value={fmt(v?.battery_v, 2)} unit=" V" cls={bat != null && bat < 30 ? "warn" : ""} />
      <Cell label="Current" value={fmt(v?.battery_a, 1)} unit=" A" />
      <Cell label="Remaining" value={bat != null ? String(bat) : "—"} unit="%" cls={bat != null && bat < 30 ? "warn" : ""} />
      <Cell label="Used" value={v?.battery_mah != null ? String(v.battery_mah) : "—"} unit=" mAh" />
      <Cell label="GPS" value={v?.gps_fix_name ?? "—"} cls={v?.gps_fix != null && v.gps_fix < 3 ? "warn" : ""} />
      <Cell label="Sats / HDOP" value={`${v?.satellites ?? "—"} / ${v?.hdop ?? "—"}`} />
      <Cell label="Waypoint" value={v?.wp_current != null ? `${v.wp_current}${v.mission_total ? ` / ${v.mission_total - 1}` : ""}` : "—"} />
      <Cell label="WP distance" value={fmt(v?.wp_dist, 0)} unit=" m" />
      <Cell label="Home dist" value={fmt(st?.home_distance_m, 0)} unit=" m" />
      <Cell label="Obstacle" value={fmt(v?.obstacle_min_m, 1)} unit=" m" cls={v?.obstacle_min_m != null && v.obstacle_min_m < 2 ? "bad" : ""} />
      <Cell label="Lat" value={v?.lat != null ? v.lat.toFixed(7) : "—"} cls={posCls} />
      <Cell label="Lon" value={v?.lon != null ? v.lon.toFixed(7) : "—"} cls={posCls} />
      <Cell label="EKF" value={v?.ekf_ok == null ? "—" : v.ekf_ok ? "OK" : "BAD"} cls={v?.ekf_ok === false ? "bad" : ""} />
      <Cell label="Link loss" value={st ? `${st.link.loss_pct}` : "—"} unit="%" cls={st && st.link.loss_pct > 10 ? "warn" : ""} />
      <Cell label="Msgs/s" value={st ? st.link.rx_rate.toFixed(0) : "—"} />
      <Cell label="Sys / state" value={v?.sysid != null ? `${v.sysid} ${v.system_status ?? ""}` : "—"} />
    </div>
  );
}
