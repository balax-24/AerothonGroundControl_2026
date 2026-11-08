export type WaypointSource = "manual" | "qr" | "planner" | "mp";
export type WaypointStatus = "draft" | "planned" | "confirmed" | "uploaded" | "active" | "reached";
export type MissionStatus =
  | "draft"
  | "planned"
  | "confirmed"
  | "uploaded"
  | "active"
  | "paused"
  | "rtl"
  | "completed"
  | "aborted"
  | "failsafe";

export interface MissionWaypoint {
  id: string;
  lat: number;
  lon: number;
  alt: number;
  source: WaypointSource;
  status: WaypointStatus;
  sequence: number;
}

export interface MissionDraft {
  id: string;
  name: string;
  status: MissionStatus;
  createdAt: string;
  source: WaypointSource;
  waypoints: MissionWaypoint[];
  previewPath: Array<{ lat: number; lon: number }>;
  target: { lat: number; lon: number } | null;
  notes: string[];
}

export interface MissionExecutionState {
  missionId: string | null;
  status: "idle" | "draft" | "uploaded" | "active" | "paused" | "rtl" | "completed" | "aborted" | "failsafe";
  activeWaypointIndex: number | null;
  progressPercent: number;
  startedAt: string | null;
  updatedAt: string;
}

export interface VehicleControlState {
  availableModes: string[];
  currentMode: string;
  lastCommand: string;
  guidedTarget?: { lat: number; lon: number; alt: number } | null;
  takeoffAltitude?: number | null;
}

export interface VehicleParameter {
  name: string;
  value: number;
  unit: string;
  category: string;
  description: string;
}

export interface BridgeStatus {
  enabled: boolean;
  connected: boolean;
  connectionString: string;
  baudRate: number;
}

export interface VehicleTelemetry {
  timestamp: string;
  latitude: number;
  longitude: number;
  altitude: number;
  groundSpeed: number;
  heading: number;
  roll: number;
  pitch: number;
  batteryPercent: number;
  voltage: number;
  gpsFix: number;
  satellitesVisible: number;
  armed: boolean;
  flightMode: string;
  missionStatus: string;
  ekfOk: boolean;
  linkQuality: number;
  lastMessage: string;
  home: { lat: number; lon: number };
  target: { lat: number; lon: number } | null;
  activeWaypointIndex: number | null;
  missionWaypoints: MissionWaypoint[];
}

export interface DetectionEvent {
  id: string;
  className: string;
  confidence: number;
  bbox: { x: number; y: number; w: number; h: number };
  frameTime: string;
  streamSource: string;
  lat?: number | null;
  lon?: number | null;
}

export interface QrScanEvent {
  id: string;
  rawValue: string;
  parsedLat: number | null;
  parsedLon: number | null;
  timestamp: string;
  confidence: number;
  sourceFrameId: string;
}

export interface SystemHealth {
  processingMode: "onboard" | "offboard";
  failoverMode: "manual" | "auto";
  activePipeline: "onboard-primary" | "offboard-primary" | "offboard-fallback";
  backendConnected: boolean;
  raspberryPiConnected: boolean;
  wifiDongleConnected: boolean;
  mavlinkConnected: boolean;
  cameraConnected: boolean;
  yoloLoaded: boolean;
  plannerReady: boolean;
  onboardPipelineHealthy: boolean;
  offboardPipelineReady: boolean;
  videoLatencyMs: number;
  telemetryLatencyMs: number;
  lastHeartbeatAgeMs: number;
  warnings: string[];
}

export interface MissionLogEntry {
  id: string;
  timestamp: string;
  level: "info" | "warning" | "critical";
  category: "mission" | "telemetry" | "vision" | "system" | "operator";
  message: string;
  metadata: Record<string, unknown>;
}

export interface DashboardBootstrap {
  telemetry: VehicleTelemetry;
  missionDraft: MissionDraft;
  missionExecution: MissionExecutionState;
  detections: DetectionEvent[];
  logs: MissionLogEntry[];
  systemHealth: SystemHealth;
  controlState: VehicleControlState;
  parameters: VehicleParameter[];
  blockedZones: Array<{ lat: number; lon: number; radius: number }>;
}
