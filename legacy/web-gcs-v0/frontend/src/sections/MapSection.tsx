import { useEffect, useState } from "react";
import { Panel } from "../components/Panel";
import type { MissionDraft, MissionWaypoint, VehicleTelemetry } from "../types/contracts";

interface Props {
  telemetry: VehicleTelemetry;
  missionDraft: MissionDraft;
  blockedZones: Array<{ lat: number; lon: number; radius: number }>;
  onSaveWaypoints: (waypoints: Array<{ id?: string; lat: number; lon: number; alt: number }>) => Promise<void>;
  onSyncVehicleMission: () => Promise<void>;
}

const projectPoint = (
  point: { lat: number; lon: number },
  bounds: { minLat: number; maxLat: number; minLon: number; maxLon: number },
) => {
  const x = ((point.lon - bounds.minLon) / (bounds.maxLon - bounds.minLon || 1)) * 100;
  const y = 100 - ((point.lat - bounds.minLat) / (bounds.maxLat - bounds.minLat || 1)) * 100;
  return { x, y };
};

const unprojectPoint = (
  point: { x: number; y: number },
  bounds: { minLat: number; maxLat: number; minLon: number; maxLon: number },
) => {
  const lon = bounds.minLon + (point.x / 100) * (bounds.maxLon - bounds.minLon || 1);
  const lat = bounds.minLat + ((100 - point.y) / 100) * (bounds.maxLat - bounds.minLat || 1);
  return { lat, lon };
};

function buildBounds(telemetry: VehicleTelemetry, missionDraft: MissionDraft, blockedZones: Props["blockedZones"]) {
  const points = [
    { lat: telemetry.latitude, lon: telemetry.longitude },
    telemetry.home,
    ...(telemetry.target ? [telemetry.target] : []),
    ...missionDraft.previewPath,
    ...blockedZones,
  ];
  const lats = points.map((point) => point.lat);
  const lons = points.map((point) => point.lon);
  return {
    minLat: Math.min(...lats) - 0.001,
    maxLat: Math.max(...lats) + 0.001,
    minLon: Math.min(...lons) - 0.001,
    maxLon: Math.max(...lons) + 0.001,
  };
}

function WaypointList({
  waypoints,
  selectedId,
  onSelect,
}: {
  waypoints: MissionWaypoint[];
  selectedId: string | null;
  onSelect: (id: string) => void;
}) {
  return (
    <div className="waypoint-list">
      {waypoints.map((waypoint) => (
        <button
          type="button"
          className={selectedId === waypoint.id ? "waypoint-row selected-waypoint" : "waypoint-row"}
          key={waypoint.id}
          onClick={() => onSelect(waypoint.id)}
        >
          <div>
            <strong>WP-{waypoint.sequence}</strong>
            <span>{waypoint.source.toUpperCase()}</span>
          </div>
          <div>
            <strong>{waypoint.lat.toFixed(4)}</strong>
            <span>{waypoint.lon.toFixed(4)}</span>
          </div>
          <div>
            <strong>{waypoint.alt.toFixed(0)}m</strong>
            <span>{waypoint.status}</span>
          </div>
        </button>
      ))}
    </div>
  );
}

export function MapSection({ telemetry, missionDraft, blockedZones, onSaveWaypoints, onSyncVehicleMission }: Props) {
  const [editableWaypoints, setEditableWaypoints] = useState<MissionWaypoint[]>(missionDraft.waypoints);
  const [selectedWaypointId, setSelectedWaypointId] = useState<string | null>(missionDraft.waypoints[1]?.id ?? missionDraft.waypoints[0]?.id ?? null);

  useEffect(() => {
    setEditableWaypoints(missionDraft.waypoints);
    setSelectedWaypointId(missionDraft.waypoints[1]?.id ?? missionDraft.waypoints[0]?.id ?? null);
  }, [missionDraft]);

  const bounds = buildBounds(telemetry, missionDraft, blockedZones);
  const vehicle = projectPoint({ lat: telemetry.latitude, lon: telemetry.longitude }, bounds);
  const home = projectPoint(telemetry.home, bounds);
  const target = telemetry.target ? projectPoint(telemetry.target, bounds) : null;
  const previewPath = missionDraft.previewPath.map((point) => projectPoint(point, bounds));
  const selectedWaypoint = editableWaypoints.find((waypoint) => waypoint.id === selectedWaypointId) ?? null;

  const updateWaypoint = (waypointId: string, patch: Partial<MissionWaypoint>) => {
    setEditableWaypoints((current) =>
      current.map((waypoint) => (waypoint.id === waypointId ? { ...waypoint, ...patch } : waypoint)),
    );
  };

  const addMidWaypoint = () => {
    const homeWaypoint = editableWaypoints[0];
    const returnWaypoint = editableWaypoints[editableWaypoints.length - 1];
    const newWaypoint: MissionWaypoint = {
      id: `draft_${Date.now()}`,
      lat: telemetry.latitude,
      lon: telemetry.longitude,
      alt: 30,
      source: "planner",
      status: "planned",
      sequence: editableWaypoints.length,
    };
    const next = [homeWaypoint, ...editableWaypoints.slice(1, -1), newWaypoint, returnWaypoint].map((waypoint, index) => ({
      ...waypoint,
      sequence: index,
    }));
    setEditableWaypoints(next);
    setSelectedWaypointId(newWaypoint.id);
  };

  return (
    <Panel title="Map and Waypoints" eyebrow="Live position, route preview, blocked zones, and web mission editing">
      <div className="map-layout">
        <div className="map-panel">
          <svg
            viewBox="0 0 100 100"
            className="mission-map"
            aria-label="Mission route map"
            onClick={(event) => {
              if (!selectedWaypointId) return;
              const rect = event.currentTarget.getBoundingClientRect();
              const x = ((event.clientX - rect.left) / rect.width) * 100;
              const y = ((event.clientY - rect.top) / rect.height) * 100;
              const geo = unprojectPoint({ x, y }, bounds);
              updateWaypoint(selectedWaypointId, { lat: geo.lat, lon: geo.lon });
            }}
          >
            <defs>
              <pattern id="grid" width="10" height="10" patternUnits="userSpaceOnUse">
                <path d="M 10 0 L 0 0 0 10" fill="none" stroke="rgba(240,230,210,0.12)" strokeWidth="0.25" />
              </pattern>
            </defs>
            <rect x="0" y="0" width="100" height="100" fill="url(#grid)" rx="6" />
            {blockedZones.map((zone, index) => {
              const projected = projectPoint(zone, bounds);
              return <circle key={index} cx={projected.x} cy={projected.y} r={zone.radius * 12000} className="blocked-zone" />;
            })}
            {previewPath.length > 1 ? (
              <polyline points={previewPath.map((point) => `${point.x},${point.y}`).join(" ")} className="route-line" />
            ) : null}
            <circle cx={home.x} cy={home.y} r="2.5" className="home-marker" />
            {target ? <circle cx={target.x} cy={target.y} r="2.5" className="target-marker" /> : null}
            <circle cx={vehicle.x} cy={vehicle.y} r="2.2" className="vehicle-marker" />
            {editableWaypoints.map((waypoint) => {
              const projected = projectPoint({ lat: waypoint.lat, lon: waypoint.lon }, bounds);
              return (
                <circle
                  key={waypoint.id}
                  cx={projected.x}
                  cy={projected.y}
                  r={selectedWaypointId === waypoint.id ? "2.1" : "1.5"}
                  className={selectedWaypointId === waypoint.id ? "editable-waypoint active-editable-waypoint" : "editable-waypoint"}
                />
              );
            })}
          </svg>
          <div className="map-legend">
            <span>Home</span>
            <span>Vehicle</span>
            <span>Target</span>
            <span>Blocked</span>
          </div>
          <div className="action-row">
            <button onClick={() => void onSyncVehicleMission()}>Sync Mission From Vehicle</button>
            <button onClick={() => addMidWaypoint()}>Add Mid Waypoint</button>
            <button
              onClick={() =>
                void onSaveWaypoints(
                  editableWaypoints.map((waypoint) => ({
                    id: waypoint.id,
                    lat: waypoint.lat,
                    lon: waypoint.lon,
                    alt: waypoint.alt,
                  })),
                )
              }
            >
              Save and Replan
            </button>
          </div>
        </div>
        <div className="waypoint-editor">
          <WaypointList waypoints={editableWaypoints} selectedId={selectedWaypointId} onSelect={setSelectedWaypointId} />
          {selectedWaypoint ? (
            <div className="control-card">
              <h3>Selected waypoint editor</h3>
              <div className="guided-grid">
                <label>
                  Latitude
                  <input
                    type="number"
                    value={selectedWaypoint.lat}
                    onChange={(event) => updateWaypoint(selectedWaypoint.id, { lat: Number(event.target.value) })}
                  />
                </label>
                <label>
                  Longitude
                  <input
                    type="number"
                    value={selectedWaypoint.lon}
                    onChange={(event) => updateWaypoint(selectedWaypoint.id, { lon: Number(event.target.value) })}
                  />
                </label>
                <label>
                  Altitude
                  <input
                    type="number"
                    value={selectedWaypoint.alt}
                    onChange={(event) => updateWaypoint(selectedWaypoint.id, { alt: Number(event.target.value) })}
                  />
                </label>
                <div className="status-box">
                  <strong>{selectedWaypoint.status}</strong>
                  <span>Click on the map to move this waypoint</span>
                </div>
              </div>
            </div>
          ) : null}
        </div>
      </div>
    </Panel>
  );
}
