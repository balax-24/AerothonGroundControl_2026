import { Panel } from "../components/Panel";
import type { DetectionEvent } from "../types/contracts";

interface Props {
  detections: DetectionEvent[];
  onImportQr: (rawValue: string) => Promise<void>;
}

export function VideoAiSection({ detections, onImportQr }: Props) {
  const primary = detections[0];

  return (
    <Panel title="Video and AI" eyebrow="SIYI feed, detections, and QR-triggered missions">
      <div className="video-layout">
        <div className="video-stage">
          <div className="video-feed">
            <div className="scanline" />
            {primary ? (
              <div
                className="bbox"
                style={{
                  left: `${primary.bbox.x * 100}%`,
                  top: `${primary.bbox.y * 100}%`,
                  width: `${primary.bbox.w * 100}%`,
                  height: `${primary.bbox.h * 100}%`,
                }}
              >
                <span>
                  {primary.className} {(primary.confidence * 100).toFixed(0)}%
                </span>
              </div>
            ) : null}
            <div className="feed-caption">SIYI A8 Mini Annotated Feed</div>
          </div>
          <div className="qr-console">
            <input id="qr-input" defaultValue="TARGET=13.0875,80.2765" />
            <button
              onClick={() => {
                const input = document.getElementById("qr-input") as HTMLInputElement | null;
                if (input?.value) {
                  void onImportQr(input.value);
                }
              }}
            >
              Simulate QR Import
            </button>
          </div>
        </div>
        <div className="detection-list">
          {detections.slice(0, 6).map((event) => (
            <article key={event.id} className="detection-card">
              <strong>{event.className}</strong>
              <span>{(event.confidence * 100).toFixed(0)}% confidence</span>
              <span>{event.lat?.toFixed(4) ?? "--"}, {event.lon?.toFixed(4) ?? "--"}</span>
            </article>
          ))}
        </div>
      </div>
    </Panel>
  );
}
