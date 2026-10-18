import jsQR from "jsqr";

// Person detection uses TensorFlow.js COCO-SSD in the browser, exactly as the existing
// pi_manual.py panel did. The library and model download from public CDNs, so this needs
// internet on the laptop the first time; QR decoding (BarcodeDetector or bundled jsQR) works offline.

export interface Box { bbox: [number, number, number, number]; score: number; class: string }
export interface QrHit { value: string; box: [number, number, number, number] | null }

let modelPromise: Promise<any> | null = null;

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

export function loadPersonModel(): Promise<any> {
  if (!modelPromise) {
    modelPromise = (async () => {
      await loadScript("https://cdn.jsdelivr.net/npm/@tensorflow/tfjs@4.22.0/dist/tf.min.js");
      await loadScript("https://cdn.jsdelivr.net/npm/@tensorflow-models/coco-ssd@2.2.3/dist/coco-ssd.min.js");
      const w = window as any;
      if (!w.cocoSsd) throw new Error("COCO-SSD unavailable");
      return w.cocoSsd.load({ base: "lite_mobilenet_v2" });
    })().catch((e) => { modelPromise = null; throw e; });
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
