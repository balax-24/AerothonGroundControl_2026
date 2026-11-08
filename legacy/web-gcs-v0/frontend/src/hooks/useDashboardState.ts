import { useEffect, useMemo, useState } from "react";
import {
  connectMavlink,
  disconnectMavlink,
  guidedGotoVehicle,
  importQr,
  loadDashboardBootstrap,
  runMissionAction,
  syncMissionFromVehicle,
  setExecutionMode,
  setFailoverMode,
  setVehicleMode,
  setVehicleParameter,
  takeoffVehicle,
  telemetrySocketUrl,
  updateMissionWaypoints,
  vehicleCommand,
  videoSocketUrl,
} from "../lib/api";
import { camelize } from "../lib/case";
import { mockDashboard } from "../lib/mockData";
import type {
  BridgeStatus,
  DashboardBootstrap,
  DetectionEvent,
  MissionDraft,
  MissionExecutionState,
  MissionLogEntry,
  QrScanEvent,
  SystemHealth,
  VehicleControlState,
  VehicleParameter,
  VehicleTelemetry,
} from "../types/contracts";

type ConnectionState = "loading" | "connected" | "degraded" | "disconnected";

export interface DashboardState {
  telemetry: VehicleTelemetry;
  missionDraft: MissionDraft;
  missionExecution: MissionExecutionState;
  detections: DetectionEvent[];
  logs: MissionLogEntry[];
  qrScans: QrScanEvent[];
  systemHealth: SystemHealth;
  controlState: VehicleControlState;
  parameters: VehicleParameter[];
  blockedZones: Array<{ lat: number; lon: number; radius: number }>;
  telemetryConnection: ConnectionState;
  videoConnection: ConnectionState;
  bridgeStatus: BridgeStatus;
  importQrValue: (rawValue: string) => Promise<void>;
  changeMode: (mode: "onboard" | "offboard") => Promise<void>;
  changeFailoverMode: (mode: "manual" | "auto") => Promise<void>;
  connectFlightController: (connectionString: string, baudRate: number) => Promise<void>;
  disconnectFlightController: () => Promise<void>;
  missionAction: (action: "confirm" | "upload" | "start" | "pause" | "rtl") => Promise<void>;
  commandVehicle: (action: "arm" | "disarm" | "land" | "hold" | "rtl") => Promise<void>;
  changeFlightMode: (mode: string) => Promise<void>;
  takeoff: (altitudeM: number) => Promise<void>;
  guidedGoto: (payload: { lat: number; lon: number; alt: number }) => Promise<void>;
  updateParameter: (name: string, value: number) => Promise<void>;
  saveMissionWaypoints: (waypoints: Array<{ id?: string; lat: number; lon: number; alt: number }>) => Promise<void>;
  syncVehicleMission: () => Promise<void>;
}

const bootstrapToQr = (): QrScanEvent[] => [
  {
    id: "qr_seed",
    rawValue: "TARGET=13.0875,80.2765",
    parsedLat: 13.0875,
    parsedLon: 80.2765,
    timestamp: new Date().toISOString(),
    confidence: 0.97,
    sourceFrameId: "seed",
  },
];

export function useDashboardState(): DashboardState {
  const [bootstrap, setBootstrap] = useState<DashboardBootstrap>(mockDashboard);
  const [qrScans, setQrScans] = useState<QrScanEvent[]>(bootstrapToQr());
  const [telemetryConnection, setTelemetryConnection] = useState<ConnectionState>("loading");
  const [videoConnection, setVideoConnection] = useState<ConnectionState>("loading");
  const [bridgeStatus, setBridgeStatus] = useState<BridgeStatus>({
    enabled: false,
    connected: false,
    connectionString: "udpin:0.0.0.0:14550",
    baudRate: 57600,
  });

  useEffect(() => {
    let mounted = true;

    loadDashboardBootstrap().then((data) => {
      if (mounted) {
        setBootstrap(data);
      }
    });

    return () => {
      mounted = false;
    };
  }, []);

  const showBackendWarning = (actionLabel: string) => {
    const message = `Cannot ${actionLabel} because the Python backend is not running or is unreachable.\n\nStart the backend service to use live controls, mission actions, QR import, and MAVLink functions.`;
    if (typeof window !== "undefined") {
      window.alert(message);
    }
    setBootstrap((current) => ({
      ...current,
      telemetry: {
        ...current.telemetry,
        lastMessage: `Backend offline: ${actionLabel} was blocked`,
      },
    }));
  };

  useEffect(() => {
    const socket = new WebSocket(telemetrySocketUrl());
    socket.onopen = () => setTelemetryConnection("connected");
    socket.onerror = () => setTelemetryConnection("degraded");
    socket.onclose = () => setTelemetryConnection("disconnected");
    socket.onmessage = (event) => {
      const payload = camelize(JSON.parse(event.data)) as Partial<DashboardBootstrap> & {
        telemetry?: VehicleTelemetry;
        missionDraft?: MissionDraft;
        missionExecution?: MissionExecutionState;
        systemHealth?: SystemHealth;
        controlState?: VehicleControlState;
      };
      setBootstrap((current) => ({
        ...current,
        telemetry: payload.telemetry ?? current.telemetry,
        missionDraft: payload.missionDraft ?? current.missionDraft,
        missionExecution: payload.missionExecution ?? current.missionExecution,
        systemHealth: payload.systemHealth ?? current.systemHealth,
        controlState: payload.controlState ?? current.controlState,
      }));
    };

    return () => socket.close();
  }, []);

  useEffect(() => {
    const socket = new WebSocket(videoSocketUrl());
    socket.onopen = () => setVideoConnection("connected");
    socket.onerror = () => setVideoConnection("degraded");
    socket.onclose = () => setVideoConnection("disconnected");
    socket.onmessage = (event) => {
      const payload = camelize(JSON.parse(event.data)) as {
        type?: "detection" | "qr";
        payload?: DetectionEvent | QrScanEvent;
        missionDraft?: MissionDraft;
      };
      if (payload.type === "detection" && payload.payload) {
        setBootstrap((current) => ({
          ...current,
          detections: [payload.payload as DetectionEvent, ...current.detections].slice(0, 12),
        }));
      }
      if (payload.type === "qr" && payload.payload) {
        setQrScans((current) => [payload.payload as QrScanEvent, ...current].slice(0, 10));
      }
      if (payload.missionDraft) {
        setBootstrap((current) => ({ ...current, missionDraft: payload.missionDraft ?? current.missionDraft }));
      }
    };

    return () => socket.close();
  }, []);

  const logs = useMemo(
    () =>
      [
        ...bootstrap.logs,
        {
          id: "local_connection",
          timestamp: new Date().toISOString(),
          level: telemetryConnection === "connected" ? "info" : "warning",
          category: "system",
          message: `Telemetry channel is ${telemetryConnection}`,
          metadata: {},
        } satisfies MissionLogEntry,
      ].slice(0, 14),
    [bootstrap.logs, telemetryConnection],
  );

  return {
    telemetry: bootstrap.telemetry,
    missionDraft: bootstrap.missionDraft,
    missionExecution: bootstrap.missionExecution,
    detections: bootstrap.detections,
    logs,
    qrScans,
    systemHealth: bootstrap.systemHealth,
    controlState: bootstrap.controlState,
    parameters: bootstrap.parameters,
    blockedZones: bootstrap.blockedZones,
    telemetryConnection,
    videoConnection,
    bridgeStatus,
    importQrValue: async (rawValue: string) => {
      try {
        const result = await importQr(rawValue);
        setBootstrap((current) => ({ ...current, missionDraft: result.missionDraft ?? current.missionDraft }));
        setQrScans((current) => [
          {
            id: `local_${Date.now()}`,
            rawValue,
            parsedLat: result.missionDraft.target?.lat ?? null,
            parsedLon: result.missionDraft.target?.lon ?? null,
            timestamp: new Date().toISOString(),
            confidence: 0.97,
            sourceFrameId: "manual-operator-input",
          },
          ...current,
        ]);
      } catch {
        void rawValue;
        showBackendWarning("import QR mission data");
      }
    },
    changeMode: async (mode) => {
      try {
        const systemHealth = await setExecutionMode(mode);
        setBootstrap((current) => ({ ...current, systemHealth }));
      } catch {
        void mode;
        showBackendWarning("change onboard/offboard mode");
      }
    },
    changeFailoverMode: async (mode) => {
      try {
        const systemHealth = await setFailoverMode(mode);
        setBootstrap((current) => ({ ...current, systemHealth }));
      } catch {
        void mode;
        showBackendWarning("change failover mode");
      }
    },
    connectFlightController: async (connectionString, baudRate) => {
      try {
        const result = await connectMavlink(connectionString, baudRate);
        setBridgeStatus(result.bridgeStatus);
      } catch {
        void connectionString;
        void baudRate;
        showBackendWarning("connect to the flight controller");
      }
    },
    disconnectFlightController: async () => {
      try {
        const result = await disconnectMavlink();
        setBridgeStatus(result.bridgeStatus);
      } catch {
        showBackendWarning("disconnect the flight controller");
      }
    },
    missionAction: async (action) => {
      try {
        const result = await runMissionAction(action);
        setBootstrap((current) => ({
          ...current,
          missionDraft: result.missionDraft ?? current.missionDraft,
          missionExecution: result.missionExecution ?? current.missionExecution,
        }));
      } catch {
        void action;
        showBackendWarning("run a mission action");
      }
    },
    commandVehicle: async (action) => {
      try {
        const result = await vehicleCommand(action);
        setBootstrap((current) => ({ ...current, controlState: result.controlState ?? current.controlState }));
      } catch {
        void action;
        showBackendWarning("send a vehicle command");
      }
    },
    changeFlightMode: async (mode) => {
      try {
        const result = await setVehicleMode(mode);
        setBootstrap((current) => ({ ...current, controlState: result.controlState ?? current.controlState }));
      } catch {
        void mode;
        showBackendWarning("change the flight mode");
      }
    },
    takeoff: async (altitudeM) => {
      try {
        const result = await takeoffVehicle(altitudeM);
        setBootstrap((current) => ({ ...current, controlState: result.controlState ?? current.controlState }));
      } catch {
        void altitudeM;
        showBackendWarning("send a takeoff command");
      }
    },
    guidedGoto: async (payload) => {
      try {
        const result = await guidedGotoVehicle(payload);
        setBootstrap((current) => ({ ...current, controlState: result.controlState ?? current.controlState }));
      } catch {
        void payload;
        showBackendWarning("send a guided goto command");
      }
    },
    updateParameter: async (name, value) => {
      try {
        const result = await setVehicleParameter(name, value);
        setBootstrap((current) => ({ ...current, parameters: result.parameters ?? current.parameters }));
      } catch {
        void name;
        void value;
        showBackendWarning("update a vehicle parameter");
      }
    },
    saveMissionWaypoints: async (waypoints) => {
      try {
        const result = await updateMissionWaypoints(waypoints);
        setBootstrap((current) => ({ ...current, missionDraft: result.missionDraft ?? current.missionDraft }));
      } catch {
        void waypoints;
        showBackendWarning("save mission waypoints");
      }
    },
    syncVehicleMission: async () => {
      try {
        const result = await syncMissionFromVehicle();
        setBootstrap((current) => ({
          ...current,
          missionDraft: result.missionDraft ?? current.missionDraft,
          missionExecution: result.missionExecution ?? current.missionExecution,
        }));
      } catch {
        showBackendWarning("sync mission data from the vehicle");
      }
    },
  };
}
