export interface Vehicle {
  sysid: number | null;
  mode: string | null;
  armed: boolean | null;
  system_status: string | null;
  vehicle_type: number | null;
  lat: number | null;
  lon: number | null;
  alt_msl: number | null;
  alt_rel: number | null;
  gps_fix: number | null;
  gps_fix_name: string | null;
  satellites: number | null;
  hdop: number | null;
  groundspeed: number | null;
  airspeed: number | null;
  heading: number | null;
  climb: number | null;
  throttle: number | null;
  roll: number | null;
  pitch: number | null;
  yaw: number | null;
  battery_v: number | null;
  battery_a: number | null;
  battery_pct: number | null;
  battery_mah: number | null;
  home_lat: number | null;
  home_lon: number | null;
  home_alt: number | null;
  wp_current: number | null;
  mission_total: number | null;
  wp_dist: number | null;
  rangefinder_m: number | null;
  obstacle_min_m: number | null;
  obstacle_ts: number | null;
  ekf_ok: boolean | null;
  vibration: number[] | null;
  rc_rssi: number | null;
  load_pct: number | null;
  servo: number[] | null;
  rc_channels: number[] | null;
}

export interface Fresh {
  heartbeat_age: number | null;
  message_age: number | null;
  position_age: number | null;
  attitude_age: number | null;
  gps_age: number | null;
  battery_age: number | null;
  heartbeat_ok: boolean;
  position_valid: boolean;
  position_stale: boolean;
}

export interface Warning {
  level: "critical" | "warning" | "info";
  code: string;
  message: string;
}

export interface Transfer {
  op: string | null;
  state: string;
  mission_type: string | null;
  progress: number;
  total: number;
  message: string;
  retries: number;
}

export type ConnState = "CONNECTED" | "CONNECTING" | "DEGRADED" | "DISCONNECTED" | "RETRYING" | "SIMULATED" | "ERROR";

export interface Subsystem {
  name: string;
  label: string;
  state: ConnState;
  detail: string;
  category: string;
  causes: string[];
  info: Record<string, any>;
  enabled: boolean;
  actionable: boolean;
  kind: string;
  last_ok: number | null;
  last_data: number | null;
  last_attempt: number | null;
  last_change: number;
  attempts: number;
  failures: number;
  retrying: boolean;
  next_retry_in: number | null;
  /** browser side: true when this is the last known value because the backend is unreachable */
  stale?: boolean;
  /** browser side: subsystem measured by the browser itself */
  local?: boolean;
}

export interface CopyInfo { how: string; at: number; count: number; link_epoch: number; source: string; current_link: boolean }

export interface ConnectionInfo {
  pi_host: string;
  pi_ssh_port: number;
  pi_gcs_port: number;
  retry_base_s: number;
  retry_max_s: number;
  health_interval_s: number;
  mavlink_connection: string;
  mavlink_baud: number;
  mavlink_port: string;
  camera_mode: string;
  camera_source: string;
  camera_stream_path: string;
  camera_off_reason: string;
  gimbal: string;
}

export interface CameraStatus {
  mode: string;
  off_reason?: string;
  simulated_source: boolean;
  external_url: string;
  video: { ok: boolean; frame_age: number | null; error: string; frames: number; restarts: number; clients: number; source: string } | null;
  gimbal: {
    sdk_responding: boolean;
    last_rx_age: number | null;
    ack_result: number | null;
    ack_age: number | null;
    send_error: string;
    zoom_requested: number | null;
    zoom_ack_result: number | null;
    attitude: { yaw: number; pitch: number; roll: number } | null;
    attitude_age: number | null;
    max_speed: number;
    target: string;
  } | null;
}

export interface Status {
  source: "LIVE" | "SITL" | "SIMULATED" | "OFFLINE";
  mode: string;
  link: { connected: boolean; port: string; error: string; rx_rate: number; rx_count: number; loss_pct: number; reconnects: number;
    epoch: number; phase: string; attempts: number; failures: number; last_rx: number | null; next_retry_in: number | null; tlog: string | null };
  vehicle: Vehicle;
  fresh: Fresh;
  now: number;
  geo: { inside_exclusion: string | null; near_exclusion_m: number | null; outside_fence: boolean; fence_margin_m: number | null };
  fence_origin: string | null;
  clock: { running: boolean; elapsed_s: number; limit_s: number; remaining_s: number; auto: boolean };
  warnings: Warning[];
  home_distance_m: number | null;
  recording: number | null;
  transfer: Transfer;
  camera: CameraStatus;
  params: { state: string; received: number; total: number; message: string };
  commands_enabled: boolean;
  session_id: string;
  role: "pi" | "laptop";
  connections: Subsystem[];
  vehicle_copies: Record<string, CopyInfo>;
}

export interface EventItem {
  id: number;
  ts: number;
  severity: string;
  category: string;
  message: string;
}

export interface MissionItem {
  command: number;
  frame: number;
  param1: number;
  param2: number;
  param3: number;
  param4: number;
  lat: number;
  lon: number;
  alt: number;
  autocontinue: number;
  label: string;
}

export interface Zone {
  name: string;
  points: number[][];
}

export interface Fence {
  inclusion: number[][];
  exclusions: Zone[];
  circle: { lat: number; lon: number; radius: number } | null;
  return_point: number[] | null;
}

export interface Plan {
  name: string;
  home: number[] | null;
  items: MissionItem[];
  fence: Fence;
  rally: { lat: number; lon: number; alt: number }[];
  cruise_speed: number;
  notes: string;
}

export interface Config {
  version: string;
  mode: string;
  source: string;
  commands_enabled: boolean;
  param_writes_enabled: boolean;
  management_enabled: boolean;
  allowed_services: string[];
  thresholds: Record<string, number>;
  threshold_defaults: Record<string, number>;
  limits: Record<string, number>;
  camera_mode: string;
  camera_external_url: string;
  heartbeat_timeout_s: number;
  modes: string[];
  commands: Record<string, { name: string; position: boolean; params: string[] }>;
  sim_home: number[];
  role: "pi" | "laptop";
  mode_switch_allowed: boolean;
  connection: ConnectionInfo;
}

export interface Validation {
  ok: boolean;
  errors: string[];
  warnings: string[];
  summary: Record<string, unknown> & { items: number; distance_m: number; est_time_s: number; max_alt_m: number; commands: string[] };
}

export const emptyPlan = (): Plan => ({
  name: "mission",
  home: null,
  items: [],
  fence: { inclusion: [], exclusions: [], circle: null, return_point: null },
  rally: [],
  cruise_speed: 5,
  notes: "",
});
