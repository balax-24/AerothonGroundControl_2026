import { MetricCard } from "../components/MetricCard";
import { Panel } from "../components/Panel";
import type { MissionDraft, MissionExecutionState, SystemHealth, VehicleTelemetry } from "../types/contracts";

interface Props {
  telemetry: VehicleTelemetry;
  missionDraft: MissionDraft;
  missionExecution: MissionExecutionState;
  systemHealth: SystemHealth;
  onAction: (action: "confirm" | "upload" | "start" | "pause" | "rtl") => Promise<void>;
  onModeChange: (mode: "onboard" | "offboard") => Promise<void>;
  onFailoverModeChange: (mode: "manual" | "auto") => Promise<void>;
}

export function MissionControlSection({
  telemetry,
  missionDraft,
  missionExecution,
  systemHealth,
  onAction,
  onModeChange,
  onFailoverModeChange,
}: Props) {
  return (
    <Panel
      title="Mission Control"
      eyebrow="Live vehicle state"
      action={
        <div className="mode-controls">
          <div className="mode-switch">
            <button
              className={systemHealth.processingMode === "onboard" ? "active" : ""}
              onClick={() => void onModeChange("onboard")}
            >
              Onboard
            </button>
            <button
              className={systemHealth.processingMode === "offboard" ? "active" : ""}
              onClick={() => void onModeChange("offboard")}
            >
              Offboard
            </button>
          </div>
          <div className="mode-switch">
            <button
              className={systemHealth.failoverMode === "auto" ? "active" : ""}
              onClick={() => void onFailoverModeChange("auto")}
            >
              Auto Failover
            </button>
            <button
              className={systemHealth.failoverMode === "manual" ? "active" : ""}
              onClick={() => void onFailoverModeChange("manual")}
            >
              Manual Failover
            </button>
          </div>
        </div>
      }
    >
      <div className="metrics-grid">
        <MetricCard label="Flight Mode" value={telemetry.flightMode} hint={telemetry.missionStatus} />
        <MetricCard label="Battery" value={`${telemetry.batteryPercent.toFixed(0)}%`} hint={`${telemetry.voltage.toFixed(1)}V`} tone={telemetry.batteryPercent > 40 ? "good" : "warn"} />
        <MetricCard label="GPS / SAT" value={`${telemetry.gpsFix}D / ${telemetry.satellitesVisible}`} hint={telemetry.ekfOk ? "EKF healthy" : "EKF degraded"} tone={telemetry.ekfOk ? "good" : "warn"} />
        <MetricCard label="Link Quality" value={`${Math.round(telemetry.linkQuality * 100)}%`} hint={`${systemHealth.telemetryLatencyMs.toFixed(0)}ms latency`} />
        <MetricCard label="Mission Progress" value={`${missionExecution.progressPercent.toFixed(0)}%`} hint={missionExecution.status.toUpperCase()} />
        <MetricCard label="Heading" value={`${telemetry.heading.toFixed(0)}°`} hint={`Roll ${telemetry.roll.toFixed(1)}° / Pitch ${telemetry.pitch.toFixed(1)}°`} />
      </div>

      <div className="status-strip">
        <div>
          <span className="strip-label">Active pipeline</span>
          <strong>{systemHealth.activePipeline}</strong>
        </div>
        <div>
          <span className="strip-label">Onboard stack</span>
          <strong>
            Pi {systemHealth.raspberryPiConnected ? "OK" : "DOWN"} / Dongle {systemHealth.wifiDongleConnected ? "OK" : "DOWN"}
          </strong>
        </div>
        <div>
          <span className="strip-label">Bridge message</span>
          <strong>{telemetry.lastMessage}</strong>
        </div>
        <div>
          <span className="strip-label">Draft source</span>
          <strong>{missionDraft.source.toUpperCase()}</strong>
        </div>
        <div>
          <span className="strip-label">Active waypoint</span>
          <strong>{missionExecution.activeWaypointIndex ?? "--"}</strong>
        </div>
        <div>
          <span className="strip-label">Fallback readiness</span>
          <strong>{systemHealth.offboardPipelineReady ? "READY" : "NOT READY"}</strong>
        </div>
      </div>

      <div className="action-row">
        <button onClick={() => void onAction("confirm")}>Confirm Draft</button>
        <button onClick={() => void onAction("upload")}>Upload Mission</button>
        <button onClick={() => void onAction("start")}>Start Mission</button>
        <button onClick={() => void onAction("pause")}>Pause</button>
        <button className="danger" onClick={() => void onAction("rtl")}>
          Return To Launch
        </button>
      </div>
    </Panel>
  );
}
