import jsQR from "jsqr";

// Person detection uses TensorFlow.js COCO-SSD in the browser, exactly as the existing
// pi_manual.py panel did. The library and model download from public CDNs, so this needs
// internet on the laptop the first time; QR decoding (BarcodeDetector or bundled jsQR) works offline.

export interface Box { bbox: [number, number, number, number]; score: number; class: string }
export interface QrHit { value: string; box: [number, number, number, number] | null }

let modelPromise: Promise<any> | null = null;

/** Detector health for the connection panel. It is separate from the video: when the
 *  detector cannot load, the raw video keeps working and detection shows as unavailable. */
export interface VisionState { state: "DISCONNECTED" | "CONNECTING" | "CONNECTED" | "ERROR" | "RETRYING"; detail: string; requested: boolean;
  lastOk: number | null; attempts: number; failures: number }
let vision: VisionState = { state: "DISCONNECTED", detail: "Off until person detection is switched on", requested: false, lastOk: null, attempts: 0, failures: 0 };
const visionListeners = new Set<(v: VisionState) => void>();
const setVision = (patch: Partial<VisionState>) => { vision = { ...vision, ...patch }; visionListeners.forEach((f) => f(vision)); };
export const getVision = () => vision;
export function subscribeVision(fn: (v: VisionState) => void): () => void { visionListeners.add(fn); return () => { visionListeners.delete(fn); }; }

/** Operator Retry for the detector: one bounded attempt, real result. */
export async function retryPersonModel(): Promise<boolean> {
  try { await loadPersonModel(); return true; } catch { return false; }
}

function loadScript(src: string): Promise<void> {
  return new Promise((resolve, reject) => {
    if (document.querySelector(`script[src="${src}"]`)) return resolve();
    const s = document.createElement("script");
    s.src = src;
    s.async = true;
    s.onload = () => resolve();
    s.onerror = () => reject(new Error(`Could not load ${src}`));
    document.head.appendChild(s);
  });
}

function withTimeout<T>(p: Promise<T>, ms: number, what: string): Promise<T> {
  return new Promise((resolve, reject) => {
    const t = window.setTimeout(() => reject(new Error(`${what} timed out`)), ms);
    p.then((v) => { window.clearTimeout(t); resolve(v); }, (e) => { window.clearTimeout(t); reject(e); });
  });
}

export function loadPersonModel(): Promise<any> {
  if (!modelPromise) {
    setVision({ requested: true, state: vision.failures ? "RETRYING" : "CONNECTING", detail: "Loading the person detector…", attempts: vision.attempts + 1 });
    modelPromise = withTimeout((async () => {
      await loadScript("https://cdn.jsdelivr.net/npm/@tensorflow/tfjs@4.22.0/dist/tf.min.js");
      await loadScript("https://cdn.jsdelivr.net/npm/@tensorflow-models/coco-ssd@2.2.3/dist/coco-ssd.min.js");
      const w = window as any;
      if (!w.cocoSsd) throw new Error("COCO-SSD unavailable");
      return w.cocoSsd.load({ base: "lite_mobilenet_v2" });
    })(), 45000, "Loading the detector").then((m) => {
      setVision({ state: "CONNECTED", detail: "Person detector ready (runs in this browser)", lastOk: Date.now(), failures: 0 });
      return m;
    }).catch((e) => {
      modelPromise = null;
      // allow the next attempt to re-add the CDN scripts
      document.querySelectorAll('script[src*="tensorflow"]').forEach((n) => { if (!(window as any).cocoSsd) n.remove(); });
      setVision({ state: "ERROR", detail: `Detector unavailable: ${e?.message ?? e}. The raw video still works. Needs internet for TF.js.`, failures: vision.failures + 1 });
      throw e;
    });
  }
  return modelPromise;
}

let detector: any = null;
const qrCanvas = document.createElement("canvas");
const qrCtx = qrCanvas.getContext("2d", { willReadFrequently: true });

export async function scanQr(img: HTMLImageElement): Promise<QrHit[]> {
  if (!img.naturalWidth) return [];
  const w = window as any;
  if ("BarcodeDetector" in w) {
    try {
      detector = detector ?? new w.BarcodeDetector({ formats: ["qr_code"] });
      const found = await detector.detect(img);
      return found.map((q: any) => ({ value: q.rawValue ?? "", box: q.boundingBox ? [q.boundingBox.x, q.boundingBox.y, q.boundingBox.width, q.boundingBox.height] : null }));
    } catch { /* fall back to jsQR */ }
  }
  if (!qrCtx) return [];
  const scale = Math.min(1, 800 / img.naturalWidth);
  qrCanvas.width = Math.round(img.naturalWidth * scale);
  qrCanvas.height = Math.round(img.naturalHeight * scale);
  qrCtx.drawImage(img, 0, 0, qrCanvas.width, qrCanvas.height);
  const data = qrCtx.getImageData(0, 0, qrCanvas.width, qrCanvas.height);
  const r = jsQR(data.data, data.width, data.height, { inversionAttempts: "attemptBoth" });
  if (!r) return [];
  const xs = [r.location.topLeftCorner.x, r.location.topRightCorner.x, r.location.bottomLeftCorner.x, r.location.bottomRightCorner.x].map((x) => x / scale);
  const ys = [r.location.topLeftCorner.y, r.location.topRightCorner.y, r.location.bottomLeftCorner.y, r.location.bottomRightCorner.y].map((y) => y / scale);
  const x0 = Math.min(...xs), y0 = Math.min(...ys);
  return [{ value: r.data, box: [x0, y0, Math.max(...xs) - x0, Math.max(...ys) - y0] }];
}
