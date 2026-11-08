import { HeroHeader } from "./sections/HeroHeader";
import { MissionControlSection } from "./sections/MissionControlSection";
import { MapSection } from "./sections/MapSection";
import { VideoAiSection } from "./sections/VideoAiSection";
import { TelemetryMirrorSection } from "./sections/TelemetryMirrorSection";
import { AnalyticsSection } from "./sections/AnalyticsSection";
import { DirectControlSection } from "./sections/DirectControlSection";
import { ParametersSection } from "./sections/ParametersSection";
import { useDashboardState } from "./hooks/useDashboardState";

export default function App() {
  const dashboard = useDashboardState();

  return (
    <div className="app-shell">
      <HeroHeader
        telemetryConnection={dashboard.telemetryConnection}
        videoConnection={dashboard.videoConnection}
      />

      <main className="dashboard-grid">
        <div className="dashboard-span-full">
          <DirectControlSection
            telemetry={dashboard.telemetry}
            controlState={dashboard.controlState}
            bridgeStatus={dashboard.bridgeStatus}
            onCommand={dashboard.commandVehicle}
            onChangeMode={dashboard.changeFlightMode}
            onTakeoff={dashboard.takeoff}
            onGuidedGoto={dashboard.guidedGoto}
            onConnectFlightController={dashboard.connectFlightController}
            onDisconnectFlightController={dashboard.disconnectFlightController}
          />
        </div>
        <div className="dashboard-span-full">
          <MissionControlSection
            telemetry={dashboard.telemetry}
            missionDraft={dashboard.missionDraft}
            missionExecution={dashboard.missionExecution}
            systemHealth={dashboard.systemHealth}
            onAction={dashboard.missionAction}
            onModeChange={dashboard.changeMode}
            onFailoverModeChange={dashboard.changeFailoverMode}
          />
        </div>
        <div className="dashboard-span-full">
          <MapSection
            telemetry={dashboard.telemetry}
            missionDraft={dashboard.missionDraft}
            blockedZones={dashboard.blockedZones}
            onSaveWaypoints={dashboard.saveMissionWaypoints}
            onSyncVehicleMission={dashboard.syncVehicleMission}
          />
        </div>
        <div className="dashboard-span-half">
          <VideoAiSection detections={dashboard.detections} onImportQr={dashboard.importQrValue} />
        </div>
        <div className="dashboard-span-half">
          <TelemetryMirrorSection telemetry={dashboard.telemetry} />
        </div>
        <div className="dashboard-span-half">
          <ParametersSection parameters={dashboard.parameters} onUpdateParameter={dashboard.updateParameter} />
        </div>
        <div className="dashboard-span-half">
          <AnalyticsSection
            logs={dashboard.logs}
            qrScans={dashboard.qrScans}
            systemHealth={dashboard.systemHealth}
          />
        </div>
      </main>

      <footer className="site-footer">
        <p>@Balaharish Copyrights reserved 2026. Aerothon Drone Web GCS.</p>
      </footer>
    </div>
  );
}
