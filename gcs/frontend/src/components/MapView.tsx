import { useEffect, useRef, useState } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { api, withToken } from "../api";
import type { Plan, Status } from "../types";

export type EditMode = "none" | "waypoint" | "fence" | "zone" | "home" | "rally";

interface Props {
  status: Status | null;
  plan?: Plan | null;
  vehiclePlan?: { items: Plan["items"] } | null;
  editMode?: EditMode;
  activeZone?: number;
  selected?: number | null;
  onSelect?: (i: number) => void;
  onMapClick?: (lat: number, lon: number) => void;
  onMoveItem?: (i: number, lat: number, lon: number) => void;
  onMoveVertex?: (kind: "fence" | "zone", zone: number, v: number, lat: number, lon: number) => void;
  detections?: { lat: number | null; lon: number | null; kind: string; value: string }[];
  compact?: boolean;
}

const TILE_ATTR: Record<string, string> = {
  osm: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
  esri: "Imagery &copy; Esri, Maxar, Earthstar Geographics",
};

const NAV_POS = new Set([16, 17, 18, 19, 21, 82, 201]);

function vehicleIcon(heading: number, stale: boolean) {
  return L.divIcon({
    className: "veh-icon",
    iconSize: [36, 36],
    iconAnchor: [18, 18],
    html: `<svg viewBox="0 0 36 36" width="36" height="36" style="transform: rotate(${heading}deg)">
      <path d="M18 3 L29 31 L18 25 L7 31 Z" fill="${stale ? "#8a8f98" : "#f59e0b"}" stroke="#111" stroke-width="2"/></svg>`,
  });
}

function wpIcon(n: string, selected: boolean, cls = "") {
  return L.divIcon({ className: `wp-icon ${selected ? "sel" : ""} ${cls}`, iconSize: [26, 26], iconAnchor: [13, 13], html: `<span>${n}</span>` });
}

export default function MapView(p: Props) {
  const el = useRef<HTMLDivElement>(null);
  const map = useRef<L.Map | null>(null);
  const layers = useRef<{ vehicle?: L.Marker; track?: L.Polyline; home?: L.Marker; plan?: L.LayerGroup; vplan?: L.LayerGroup; det?: L.LayerGroup; tiles?: L.TileLayer }>({});
  const lastTs = useRef(0);
  const centered = useRef(false);
  const [follow, setFollow] = useState(false);
  const [tileSrc, setTileSrc] = useState<string>(() => { try { return localStorage.getItem("gcs_tiles") ?? "esri"; } catch { return "esri"; } });
  const [tileErrors, setTileErrors] = useState(0);
  const cb = useRef(p);
  cb.current = p;

  // create map once
  useEffect(() => {
    if (!el.current || map.current) return;
    const m = L.map(el.current, { zoomControl: true, attributionControl: true, maxZoom: 21 }).setView([20.5, 78.9], 5);
    map.current = m;
    layers.current.track = L.polyline([], { color: "#f97316", weight: 3, opacity: 0.85 }).addTo(m);
    layers.current.plan = L.layerGroup().addTo(m);
    layers.current.vplan = L.layerGroup().addTo(m);
    layers.current.det = L.layerGroup().addTo(m);
    m.on("click", (e: L.LeafletMouseEvent) => cb.current.onMapClick?.(e.latlng.lat, e.latlng.lng));
    m.on("dragstart", () => setFollow(false));
    const ro = new ResizeObserver(() => m.invalidateSize());
    ro.observe(el.current);
    return () => { ro.disconnect(); m.remove(); map.current = null; };
  }, []);

  // tiles via backend cache
  useEffect(() => {
    const m = map.current;
    if (!m) return;
    layers.current.tiles?.remove();
    setTileErrors(0);
    const t = L.tileLayer(withToken(`/api/tiles/${tileSrc}/{z}/{x}/{y}.png`), { maxZoom: 21, maxNativeZoom: 19, attribution: TILE_ATTR[tileSrc] });
    t.on("tileerror", () => setTileErrors((n) => n + 1));
    t.on("tileload", () => setTileErrors(0));
    t.addTo(m);
    t.bringToBack();
    layers.current.tiles = t;
    try { localStorage.setItem("gcs_tiles", tileSrc); } catch { /* ignore */ }
  }, [tileSrc]);

  // Retry from the Map tiles notification / connection panel: reload tiles that failed
  useEffect(() => {
    const h = () => { setTileErrors(0); layers.current.tiles?.redraw(); };
    window.addEventListener("gcs:tiles-retry", h);
    window.addEventListener("online", h);
    return () => { window.removeEventListener("gcs:tiles-retry", h); window.removeEventListener("online", h); };
  }, []);

  // breadcrumb track (incremental)
  useEffect(() => {
    let stop = false;
    const poll = async () => {
      try {
        const r = await api<{ points: number[][] }>(`/api/track?since=${lastTs.current}`);
        if (stop || !layers.current.track) return;
        if (r.points.length) {
          for (const pt of r.points) layers.current.track.addLatLng([pt[0], pt[1]]);
          lastTs.current = r.points[r.points.length - 1][3];
        }
      } catch { /* backend unreachable; status bar shows it */ }
    };
    poll();
    const t = window.setInterval(poll, 1000);
    return () => { stop = true; window.clearInterval(t); };
  }, []);

  // vehicle + home (in-place updates)
  const v = p.status?.vehicle;
  const fresh = p.status?.fresh;
  useEffect(() => {
    const m = map.current;
    if (!m || !v) return;
    const valid = !!fresh?.position_valid;
    if (v.lat !== null && v.lon !== null) {
      const ll: L.LatLngExpression = [v.lat, v.lon];
      const icon = vehicleIcon(v.heading ?? v.yaw ?? 0, !valid);
      if (!layers.current.vehicle) layers.current.vehicle = L.marker(ll, { icon, zIndexOffset: 1000, interactive: false }).addTo(m);
      else layers.current.vehicle.setLatLng(ll).setIcon(icon);
      if (!centered.current) { m.setView(ll, 18); centered.current = true; }
      if (follow && valid) m.panTo(ll, { animate: false });
    } else if (layers.current.vehicle) {
      layers.current.vehicle.remove();
      layers.current.vehicle = undefined;
    }
    if (v.home_lat !== null && v.home_lon !== null) {
      const ll: L.LatLngExpression = [v.home_lat, v.home_lon];
      if (!layers.current.home) layers.current.home = L.marker(ll, { icon: L.divIcon({ className: "home-icon", html: "H", iconSize: [24, 24], iconAnchor: [12, 12] }), interactive: false }).addTo(m);
      else layers.current.home.setLatLng(ll);
    }
  }, [v?.lat, v?.lon, v?.heading, v?.yaw, v?.home_lat, v?.home_lon, fresh?.position_valid, follow]);

  // plan layers (rebuilt on change: small)
  useEffect(() => {
    const g = layers.current.plan;
    const m = map.current;
    if (!g || !m) return;
    g.clearLayers();
    const plan = p.plan;
    if (!plan) return;
    const f = plan.fence;
    const editing = p.editMode && p.editMode !== "none";
    if (f.inclusion.length) {
      L.polygon(f.inclusion as L.LatLngExpression[], { color: "#22c55e", weight: 2, fillOpacity: 0.04, dashArray: "6 4", interactive: false }).addTo(g);
      if (p.editMode === "fence") f.inclusion.forEach((pt, i) => vertex(g, pt, "#22c55e", (ll) => cb.current.onMoveVertex?.("fence", 0, i, ll.lat, ll.lng)));
    }
    f.exclusions.forEach((z, zi) => {
      if (z.points.length >= 2) {
        L.polygon(z.points as L.LatLngExpression[], { color: "#ef4444", weight: 2, fillColor: "#ef4444", fillOpacity: 0.25, interactive: false })
          .bindTooltip(z.name, { permanent: false }).addTo(g);
      }
      if (p.editMode === "zone" && p.activeZone === zi) z.points.forEach((pt, i) => vertex(g, pt, "#ef4444", (ll) => cb.current.onMoveVertex?.("zone", zi, i, ll.lat, ll.lng)));
    });
    if (f.circle) L.circle([f.circle.lat, f.circle.lon], { radius: f.circle.radius, color: "#22c55e", fill: false, dashArray: "4 4", interactive: false }).addTo(g);
    plan.rally.forEach((r) => L.marker([r.lat, r.lon], { icon: L.divIcon({ className: "rally-icon", html: "R", iconSize: [20, 20], iconAnchor: [10, 10] }), interactive: false }).addTo(g));
    if (plan.home) L.marker([plan.home[0], plan.home[1]], { icon: L.divIcon({ className: "home-icon plan", html: "H", iconSize: [22, 22], iconAnchor: [11, 11] }), interactive: false }).addTo(g);

    const route: L.LatLngExpression[] = plan.home ? [[plan.home[0], plan.home[1]]] : [];
    const positions = new Map<string, number>();
    plan.items.forEach((it, i) => {
      if (!NAV_POS.has(it.command) || (it.lat === 0 && it.lon === 0)) return;
      const key = `${it.lat.toFixed(6)},${it.lon.toFixed(6)}`;
      route.push([it.lat, it.lon]);
      const stack = positions.get(key) ?? 0;
      positions.set(key, stack + 1);
      const mk = L.marker([it.lat, it.lon], {
        icon: wpIcon(String(i + 1), p.selected === i, it.command === 21 ? "land" : ""),
        draggable: !!editing,
        zIndexOffset: stack * 10,
        title: `${i + 1}: ${it.label || ""} ${it.alt} m`,
      }).addTo(g);
      mk.on("click", (e) => { L.DomEvent.stopPropagation(e); cb.current.onSelect?.(i); });
      mk.on("dragend", () => { const ll = mk.getLatLng(); cb.current.onMoveItem?.(i, ll.lat, ll.lng); });
    });
    if (route.length > 1) L.polyline(route, { color: "#38bdf8", weight: 2.5, opacity: 0.9, interactive: false }).addTo(g);
  }, [p.plan, p.editMode, p.activeZone, p.selected]);

  // mission confirmed on vehicle (dashed overlay)
  useEffect(() => {
    const g = layers.current.vplan;
    if (!g) return;
    g.clearLayers();
    const items = p.vehiclePlan?.items ?? [];
    const pts = items.filter((it) => NAV_POS.has(it.command) && !(it.lat === 0 && it.lon === 0)).map((it) => [it.lat, it.lon] as L.LatLngExpression);
    if (pts.length > 1) L.polyline(pts, { color: "#a78bfa", weight: 2, dashArray: "3 6", interactive: false }).addTo(g);
  }, [p.vehiclePlan]);

  // detections (QR / observations)
  useEffect(() => {
    const g = layers.current.det;
    if (!g) return;
    g.clearLayers();
    (p.detections ?? []).forEach((d) => {
      if (d.lat === null || d.lon === null) return;
      L.circleMarker([d.lat, d.lon], { radius: 6, color: d.kind === "qr" ? "#38bdf8" : "#eab308", fillOpacity: 0.8 })
        .bindTooltip(`${d.kind}: ${d.value}`).addTo(g);
    });
  }, [p.detections]);

  const centerVehicle = () => {
    if (v?.lat != null && v?.lon != null) map.current?.setView([v.lat, v.lon], Math.max(map.current.getZoom(), 17));
  };
  const fitPlan = () => {
    const pts: L.LatLngExpression[] = [];
    p.plan?.items.forEach((it) => { if (it.lat || it.lon) pts.push([it.lat, it.lon]); });
    p.plan?.fence.inclusion.forEach((x) => pts.push([x[0], x[1]]));
    if (pts.length) map.current?.fitBounds(L.latLngBounds(pts), { padding: [30, 30] });
  };
  const clearTrack = async () => {
    await api("/api/track/clear", { body: {} });
    layers.current.track?.setLatLngs([]);
  };

  // freshness badge
  let posText = "No position";
  let posCls = "bad";
  if (v && fresh) {
    if (v.gps_fix !== null && v.gps_fix < 3) { posText = `NO GPS FIX (${v.gps_fix_name})`; posCls = "bad"; }
    if (fresh.position_valid) { posText = `Position ${fresh.position_age?.toFixed(1)}s`; posCls = "ok"; }
    else if (fresh.position_stale) { posText = `STALE position ${fresh.position_age?.toFixed(0)}s`; posCls = "warn"; }
  }

  return (
    <div className={`map-wrap ${p.compact ? "compact" : ""}`}>
      <div ref={el} className="map" />
      <div className="map-overlay tl">
        <span className={`pill ${posCls}`}>{posText}</span>
        {p.status?.source && <span className={`pill src-${p.status.source}`}>{p.status.source}</span>}
        {tileErrors > 3 && <span className="pill warn" role="status">Map tiles unavailable (offline / not cached). Telemetry, track and planning still work.</span>}
      </div>
      <div className="map-overlay tr col">
        <select value={tileSrc} onChange={(e) => setTileSrc(e.target.value)} title="Map imagery">
          <option value="esri">Satellite</option>
          <option value="osm">Street</option>
        </select>
        <button onClick={centerVehicle} title="Center on vehicle">⌖</button>
        <button className={follow ? "on" : ""} onClick={() => setFollow((f) => !f)} title="Follow vehicle">Follow</button>
        {p.plan && <button onClick={fitPlan} title="Zoom to plan">Fit plan</button>}
        <button onClick={clearTrack} title="Clear the displayed flight track">Clear track</button>
      </div>
      {p.editMode && p.editMode !== "none" && <div className="map-overlay bl"><span className="pill info">Click map to add {p.editMode === "zone" ? "red-zone vertex" : p.editMode === "fence" ? "geofence vertex" : p.editMode}</span></div>}
    </div>
  );
}

function vertex(g: L.LayerGroup, pt: number[], color: string, onMove: (ll: L.LatLng) => void) {
  const mk = L.marker([pt[0], pt[1]], {
    draggable: true,
    icon: L.divIcon({ className: "vtx-icon", html: `<i style="background:${color}"></i>`, iconSize: [14, 14], iconAnchor: [7, 7] }),
  }).addTo(g);
  mk.on("click", (e) => L.DomEvent.stopPropagation(e));
  mk.on("dragend", () => onMove(mk.getLatLng()));
}
