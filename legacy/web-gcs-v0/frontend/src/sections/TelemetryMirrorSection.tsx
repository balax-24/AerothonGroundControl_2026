import { Panel } from "../components/Panel";
import type { VehicleTelemetry } from "../types/contracts";

export function TelemetryMirrorSection({ telemetry }: { telemetry: VehicleTelemetry }) {
  const rows = [
    ["Latitude", telemetry.latitude.toFixed(6)],
    ["Longitude", telemetry.longitude.toFixed(6)],
    ["Altitude", `${telemetry.altitude.toFixed(1)} m`],
    ["Ground Speed", `${telemetry.groundSpeed.toFixed(1)} m/s`],
    ["Heading", `${telemetry.heading.toFixed(0)}°`],
    ["Roll / Pitch", `${telemetry.roll.toFixed(1)}° / ${telemetry.pitch.toFixed(1)}°`],
    ["Battery", `${telemetry.batteryPercent.toFixed(0)}% (${telemetry.voltage.toFixed(1)}V)`],
    ["GPS / Sats", `${telemetry.gpsFix} / ${telemetry.satellitesVisible}`],
    ["Armed", telemetry.armed ? "Yes" : "No"],
    ["Flight Mode", telemetry.flightMode],
    ["Mission Status", telemetry.missionStatus],
    ["Bridge Message", telemetry.lastMessage],
  ];

  return (
    <Panel title="Telemetry and Mission Planner Mirror" eyebrow="Normalized vehicle state exposed to the browser">
      <div className="telemetry-table">
        {rows.map(([label, value]) => (
          <div key={label} className="telemetry-row">
            <span>{label}</span>
            <strong>{value}</strong>
          </div>
        ))}
      </div>
    </Panel>
  );
}
