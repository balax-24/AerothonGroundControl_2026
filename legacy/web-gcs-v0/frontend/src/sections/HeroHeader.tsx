import { Badge } from "../components/Badge";

interface HeroHeaderProps {
  telemetryConnection: string;
  videoConnection: string;
}

export function HeroHeader({ telemetryConnection, videoConnection }: HeroHeaderProps) {
  return (
    <header className="hero">
      <div>
        <p className="eyebrow">Aerothon Ground Control</p>
        <h1>One dashboard for mission control, AI ops, and QR-guided routing.</h1>
        <p className="hero-copy">
          This dashboard unifies SIYI A8 Mini video, MAVLink telemetry, A* path previews, YOLO detections,
          and draft-first mission uploads for a single-flight-team demo workflow.
        </p>
      </div>
      <div className="hero-status">
        <Badge tone={telemetryConnection === "connected" ? "good" : "warn"}>Telemetry {telemetryConnection}</Badge>
        <Badge tone={videoConnection === "connected" ? "good" : "warn"}>Video {videoConnection}</Badge>
      </div>
    </header>
  );
}
