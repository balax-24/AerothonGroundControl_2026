import { Panel } from "../components/Panel";
import type { MissionLogEntry, QrScanEvent, SystemHealth } from "../types/contracts";

interface Props {
  logs: MissionLogEntry[];
  qrScans: QrScanEvent[];
  systemHealth: SystemHealth;
}

export function AnalyticsSection({ logs, qrScans, systemHealth }: Props) {
  return (
    <Panel title="Logs and Analytics" eyebrow="Operator evidence, QR history, and health traces">
      <div className="analytics-layout">
        <div className="analytics-column">
          <h3>Mission timeline</h3>
          <div className="timeline">
            {logs.map((entry) => (
              <article key={entry.id} className={`timeline-item level-${entry.level}`}>
                <p>{entry.message}</p>
                <small>
                  {entry.category} · {new Date(entry.timestamp).toLocaleTimeString()}
                </small>
              </article>
            ))}
          </div>
        </div>
        <div className="analytics-column">
          <h3>QR scan history</h3>
          <div className="timeline">
            {qrScans.map((scan) => (
              <article key={scan.id} className="timeline-item level-info">
                <p>{scan.rawValue}</p>
                <small>
                  {scan.parsedLat?.toFixed(4) ?? "--"}, {scan.parsedLon?.toFixed(4) ?? "--"} ·{" "}
                  {(scan.confidence * 100).toFixed(0)}%
                </small>
              </article>
            ))}
          </div>
        </div>
        <div className="analytics-column">
          <h3>System evidence</h3>
          <div className="evidence-card">
            <p>Video latency: {systemHealth.videoLatencyMs.toFixed(0)} ms</p>
            <p>Telemetry latency: {systemHealth.telemetryLatencyMs.toFixed(0)} ms</p>
            <p>Heartbeat age: {systemHealth.lastHeartbeatAgeMs.toFixed(0)} ms</p>
            <ul>
              {systemHealth.warnings.map((warning) => (
                <li key={warning}>{warning}</li>
              ))}
            </ul>
          </div>
        </div>
      </div>
    </Panel>
  );
}
