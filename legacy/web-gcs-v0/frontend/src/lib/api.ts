import { camelize } from "./case";
import { mockDashboard } from "./mockData";
import type {
  BridgeStatus,
  DashboardBootstrap,
  MissionDraft,
  MissionExecutionState,
  SystemHealth,
  VehicleControlState,
  VehicleParameter,
} from "../types/contracts";

const API_BASE = import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
    ...init,
  });

  if (!response.ok) {
    const detail = await response.text();
    throw new Error(detail || `Request failed: ${response.status}`);
  }

  return camelize(await response.json()) as T;
}

export async function loadDashboardBootstrap(): Promise<DashboardBootstrap> {
  try {
    return await request<DashboardBootstrap>("/api/dashboard/bootstrap");
  } catch {
    return {
      ...mockDashboard,
      telemetry: {
        ...mockDashboard.telemetry,
        lastMessage: "Frontend demo mode active. Backend offline.",
      },
      systemHealth: {
        ...mockDashboard.systemHealth,
        backendConnected: false,
        mavlinkConnected: false,
        warnings: ["Frontend-only demo mode. Start the Python backend for live APIs and MAVLink control."],
      },
    };
  }
}

export async function setExecutionMode(mode: "onboard" | "offboard"): Promise<SystemHealth> {
  return request<SystemHealth>(`/api/system/mode/${mode}`, { method: "POST" });
}

export async function setFailoverMode(mode: "manual" | "auto"): Promise<SystemHealth> {
  return request<SystemHealth>(`/api/system/failover/${mode}`, { method: "POST" });
}

export async function connectMavlink(connectionString: string, baudRate: number): Promise<{ bridgeStatus: BridgeStatus; connected: boolean }> {
  return request<{ bridgeStatus: BridgeStatus; connected: boolean }>("/api/system/mavlink/connect", {
    method: "POST",
    body: JSON.stringify({ connectionString, baudRate }),
  });
}

export async function disconnectMavlink(): Promise<{ bridgeStatus: BridgeStatus; connected: boolean }> {
  return request<{ bridgeStatus: BridgeStatus; connected: boolean }>("/api/system/mavlink/disconnect", {
    method: "POST",
  });
}

export async function importQr(rawValue: string): Promise<{ missionDraft: MissionDraft }> {
  return request<{ missionDraft: MissionDraft }>("/api/mission/qr-import", {
    method: "POST",
    body: JSON.stringify({ rawValue, sourceFrameId: "operator-console", confidence: 0.97 }),
  });
}

export async function createManualDraft(payload: { name: string; lat: number; lon: number; alt: number }) {
  return request<MissionDraft>("/api/mission/draft/manual", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function updateMissionWaypoints(waypoints: Array<{ id?: string; lat: number; lon: number; alt: number }>) {
  return request<{ missionDraft: MissionDraft }>("/api/mission/draft/waypoints", {
    method: "POST",
    body: JSON.stringify({ waypoints, source: "planner" }),
  });
}

export async function syncMissionFromVehicle() {
  return request<{ missionDraft: MissionDraft; missionExecution?: MissionExecutionState }>("/api/mission/sync-from-vehicle", {
    method: "POST",
  });
}

export async function runMissionAction(
  action: "confirm" | "upload" | "start" | "pause" | "rtl",
): Promise<{ missionDraft?: MissionDraft; missionExecution?: MissionExecutionState }> {
  return request<{ missionDraft?: MissionDraft; missionExecution?: MissionExecutionState }>(`/api/mission/${action}`, {
    method: "POST",
  });
}

export async function vehicleCommand(
  action: "arm" | "disarm" | "land" | "hold" | "rtl",
): Promise<{ controlState: VehicleControlState }> {
  return request<{ controlState: VehicleControlState }>(`/api/vehicle/${action}`, { method: "POST" });
}

export async function setVehicleMode(mode: string): Promise<{ controlState: VehicleControlState }> {
  return request<{ controlState: VehicleControlState }>("/api/vehicle/mode", {
    method: "POST",
    body: JSON.stringify({ mode }),
  });
}

export async function takeoffVehicle(altitudeM: number): Promise<{ controlState: VehicleControlState }> {
  return request<{ controlState: VehicleControlState }>("/api/vehicle/takeoff", {
    method: "POST",
    body: JSON.stringify({ altitudeM }),
  });
}

export async function guidedGotoVehicle(payload: {
  lat: number;
  lon: number;
  alt: number;
}): Promise<{ controlState: VehicleControlState }> {
  return request<{ controlState: VehicleControlState }>("/api/vehicle/guided-goto", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function setVehicleParameter(name: string, value: number): Promise<{ parameters: VehicleParameter[] }> {
  return request<{ parameters: VehicleParameter[] }>(`/api/vehicle/parameters/${name}`, {
    method: "POST",
    body: JSON.stringify({ value }),
  });
}

export function telemetrySocketUrl() {
  return API_BASE.replace(/^http/, "ws") + "/ws/telemetry";
}

export function videoSocketUrl() {
  return API_BASE.replace(/^http/, "ws") + "/ws/video-events";
}
