import { useState } from "react";
import { Panel } from "../components/Panel";
import type { BridgeStatus, VehicleControlState, VehicleTelemetry } from "../types/contracts";

interface Props {
  telemetry: VehicleTelemetry;
  controlState: VehicleControlState;
  bridgeStatus: BridgeStatus;
  onCommand: (action: "arm" | "disarm" | "land" | "hold" | "rtl") => Promise<void>;
  onChangeMode: (mode: string) => Promise<void>;
  onTakeoff: (altitudeM: number) => Promise<void>;
  onGuidedGoto: (payload: { lat: number; lon: number; alt: number }) => Promise<void>;
  onConnectFlightController: (connectionString: string, baudRate: number) => Promise<void>;
  onDisconnectFlightController: () => Promise<void>;
}

export function DirectControlSection({
  telemetry,
  controlState,
  bridgeStatus,
  onCommand,
  onChangeMode,
  onTakeoff,
  onGuidedGoto,
  onConnectFlightController,
  onDisconnectFlightController,
}: Props) {
  const [takeoffAlt, setTakeoffAlt] = useState(controlState.takeoffAltitude ?? 20);
  const [gotoLat, setGotoLat] = useState(telemetry.target?.lat ?? telemetry.latitude);
  const [gotoLon, setGotoLon] = useState(telemetry.target?.lon ?? telemetry.longitude);
  const [gotoAlt, setGotoAlt] = useState(25);
  const [connectionString, setConnectionString] = useState(bridgeStatus.connectionString);
  const [baudRate, setBaudRate] = useState(bridgeStatus.baudRate);

  return (
    <Panel title="Direct Web GCS Control" eyebrow="Core browser-based vehicle control without desktop Mission Planner">
      <div className="control-grid">
        <div className="control-card control-card-wide">
          <h3>Flight controller link</h3>
          <div className="control-link-grid">
            <label>
              MAVLink connection
              <input value={connectionString} onChange={(event) => setConnectionString(event.target.value)} />
            </label>
            <label>
              Baud rate
              <input type="number" value={baudRate} onChange={(event) => setBaudRate(Number(event.target.value))} />
            </label>
            <div className="status-box">
              <strong>{bridgeStatus.connected ? "Connected" : "Disconnected"}</strong>
              <span>{bridgeStatus.enabled ? "Bridge enabled" : "Bridge disabled"}</span>
            </div>
            <div className="action-row">
              <button onClick={() => void onConnectFlightController(connectionString, baudRate)}>Connect FC</button>
              <button onClick={() => void onDisconnectFlightController()}>Disconnect FC</button>
            </div>
          </div>
        </div>

        <div className="control-card">
          <h3>Vehicle actions</h3>
          <div className="action-row">
            <button onClick={() => void onCommand("arm")}>Arm</button>
            <button onClick={() => void onCommand("disarm")}>Disarm</button>
            <button onClick={() => void onCommand("hold")}>Hold</button>
            <button onClick={() => void onCommand("land")}>Land</button>
            <button className="danger" onClick={() => void onCommand("rtl")}>
              RTL
            </button>
          </div>
        </div>

        <div className="control-card">
          <h3>Flight mode</h3>
          <div className="chip-row">
            {controlState.availableModes.map((mode) => (
              <button
                key={mode}
                className={controlState.currentMode === mode ? "chip active-chip" : "chip"}
                onClick={() => void onChangeMode(mode)}
              >
                {mode}
              </button>
            ))}
          </div>
        </div>

        <div className="control-card">
          <h3>Takeoff</h3>
          <div className="form-row">
            <label>
              Altitude (m)
              <input type="number" value={takeoffAlt} onChange={(event) => setTakeoffAlt(Number(event.target.value))} />
            </label>
            <button onClick={() => void onTakeoff(takeoffAlt)}>Takeoff</button>
          </div>
        </div>

        <div className="control-card control-card-wide">
          <h3>Guided goto</h3>
          <div className="guided-grid">
            <label>
              Latitude
              <input type="number" value={gotoLat} onChange={(event) => setGotoLat(Number(event.target.value))} />
            </label>
            <label>
              Longitude
              <input type="number" value={gotoLon} onChange={(event) => setGotoLon(Number(event.target.value))} />
            </label>
            <label>
              Altitude
              <input type="number" value={gotoAlt} onChange={(event) => setGotoAlt(Number(event.target.value))} />
            </label>
            <button onClick={() => void onGuidedGoto({ lat: gotoLat, lon: gotoLon, alt: gotoAlt })}>Send Guided Goto</button>
          </div>
        </div>
      </div>

      <div className="status-strip">
        <div>
          <span className="strip-label">Current mode</span>
          <strong>{controlState.currentMode}</strong>
        </div>
        <div>
          <span className="strip-label">Last command</span>
          <strong>{controlState.lastCommand}</strong>
        </div>
        <div>
          <span className="strip-label">Guided target</span>
          <strong>
            {controlState.guidedTarget
              ? `${controlState.guidedTarget.lat.toFixed(4)}, ${controlState.guidedTarget.lon.toFixed(4)}`
              : "Not set"}
          </strong>
        </div>
      </div>
    </Panel>
  );
}
