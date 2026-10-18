/*
  Browser reliability test: laptop GCS (OFFLINE mode) watching a fake Pi.
  Starts its own backend and fake Pi; nothing touches real hardware.

    cd GCS/frontend && npm run build
    node e2e/reliability.e2e.mjs

  Env: PYTHON (backend venv python, default python3), PLAYWRIGHT_MODULE (default "playwright"),
       CHROMIUM (browser executable, optional), E2E_OUT (screenshots + data, default a temp folder).
  Exit code 0 only when every check passes.
*/
import { spawn } from "node:child_process";
import { mkdtempSync, mkdirSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
const { chromium } = await import(process.env.PLAYWRIGHT_MODULE || "playwright");
const here = dirname(fileURLToPath(import.meta.url));
const backendDir = resolve(here, "../../backend");
const PY = process.env.PYTHON || "python3";
const out = process.env.E2E_OUT || mkdtempSync(join(tmpdir(), "gcs-e2e-"));
const shots = join(out, "shots");
mkdirSync(shots, { recursive: true });
const PORT = 8765, FAKE_SSH = 28922, FAKE_GCS = 28901;
const base = `http://127.0.0.1:${PORT}`;
let backend = null;
const startBackend = () => {
  backend = spawn(PY, ["-m", "gcs.main"], {
    cwd: backendDir, stdio: "ignore",
    env: { ...process.env, GCS_MODE: "offline", GCS_ROLE: "laptop", GCS_HOST: "127.0.0.1", GCS_PORT: String(PORT), GCS_TOKEN: "test",
      PI_HOST: "127.0.0.1", PI_SSH_PORT: String(FAKE_SSH), PI_GCS_PORT: String(FAKE_GCS), RETRY_BASE_S: "1", RETRY_MAX_S: "4",
      TILE_CHECK_URL: "http://127.0.0.1:9/x", GCS_DATA_DIR: join(out, "data"), CAMERA_MODE: "builtin", ALLOW_VEHICLE_COMMANDS: "true", SIM_PORT: "14611" },
  });
};
const waitHealth = async () => { for (let i = 0; i < 60; i++) { try { if ((await fetch(base + "/api/health")).ok) return; } catch { } await new Promise((r) => setTimeout(r, 500)); } throw new Error("backend did not start"); };
try { await fetch(base + "/api/health"); console.error(`Port ${PORT} is already in use; stop that GCS first.`); process.exit(2); } catch { }
startBackend();
await waitHealth();
const browser = await chromium.launch(process.env.CHROMIUM ? { executablePath: process.env.CHROMIUM } : {});
const ctx = await browser.newContext({ viewport: { width: 1500, height: 900 } });
const page = await ctx.newPage();
const errors = [];
page.on("pageerror", (e) => errors.push("pageerror: " + e.message));
const results = [];
const check = (name, ok, extra = "") => { results.push(`${ok ? "PASS" : "FAIL"}  ${name}${extra ? "  · " + extra : ""}`); };
const sleep = (ms) => page.waitForTimeout(ms);
const toastTexts = async () => (await page.locator(".toast2").allInnerTexts()).map((t) => t.replace(/\n/g, " | "));

// ---- Scenario: Pi unreachable at launch (SSH refused); laptop GCS stays usable
await page.goto(base + "/?token=test#Plan");
await sleep(6000);
const dlg = page.locator(".conn-dialog");
check("popup appears for unreachable Pi", await dlg.isVisible() && /Raspberry Pi unavailable/.test(await dlg.innerText()), (await dlg.innerText().catch(() => "")).split("\n")[0]);
const ts = await toastTexts();
check("bottom-right toast appears", ts.some((t) => /Raspberry Pi unavailable/.test(t)), ts.join(" // ").slice(0, 160));
check("no duplicate toast for implied Pi GCS service failure", !ts.some((t) => /Pi GCS service/.test(t)));
await page.screenshot({ path: `${shots}/1-pi-unreachable.png` });
// interface stays usable behind the popup: add waypoints with the map
await page.click("button:text('+ Waypoints')");
const map = page.locator(".leaflet-container").first();
const box = await map.boundingBox();
for (const [dx, dy] of [[0.4, 0.4], [0.55, 0.45], [0.6, 0.6]]) await page.mouse.click(box.x + box.width * dx, box.y + box.height * dy);
await sleep(800);
const items = await page.locator("h4:has-text('Mission items')").innerText();
check("mission editor works while the Pi is down", /\(3\)/.test(items), items);
// Retry from the dialog: real attempt, shows spinner, then failure with count
const retryBtn = dlg.locator("button:text('Retry')");
await retryBtn.click();
await sleep(150);
const spinning = await dlg.locator("button[aria-busy='true']").count();
await sleep(3000);
const t2 = await toastTexts();
check("Retry shows progress and real failed result", t2.some((t) => /Retry failed/.test(t) && /×\d/.test(t)), t2.find((t) => /Retry failed/.test(t))?.slice(0, 150) + ` (spinner seen: ${spinning > 0})`);
// Dismiss popup and toast; automatic retries continue
await dlg.locator("button:text('Dismiss')").click();
await page.locator(".toast2:has-text('Raspberry Pi unavailable') .toast2-close").click();
await sleep(600);
check("dismissed toast stays hidden", !(await toastTexts()).some((t) => /Raspberry Pi unavailable/.test(t)));
const apiSubs = async () => (await (await fetch(base + "/api/connections", { headers: { "X-GCS-Token": "test" } })).json()).subsystems;
const before = (await apiSubs()).find((s) => s.name === "pi_ssh").attempts;
await sleep(5000);
const after = (await apiSubs()).find((s) => s.name === "pi_ssh").attempts;
check("automatic retries continue after dismissing", after > before, `attempts ${before} -> ${after}`);
check("no new toast while retries keep failing", !(await toastTexts()).some((t) => /Raspberry Pi unavailable/.test(t)));

// ---- Network restored: fake Pi comes up, success toast
const fake = spawn(PY, [join(here, "fakepi.py"), String(FAKE_SSH), String(FAKE_GCS)], { stdio: "ignore" });
let recovered = false;
for (let i = 0; i < 30 && !recovered; i++) { await sleep(500); recovered = (await toastTexts()).some((t) => /reconnected/.test(t) && /Raspberry Pi/.test(t)); }
check("recovery shows a success toast", recovered, (await toastTexts()).join(" // ").slice(0, 160));
await page.screenshot({ path: `${shots}/2-pi-recovered.png` });

// ---- Settings: connection panel, validation, diagnostics
await page.click("nav.tabs >> text=Settings");
await sleep(800);
const panel = page.locator("#connections");
check("connection panel lists each subsystem", (await panel.locator(".conn-row").count()) >= 6, `${await panel.locator(".conn-row").count()} rows`);
await panel.locator("input[placeholder*='ignite.local']").fill("999.1.1.1");
check("invalid IP is rejected in the form", /Not a valid IPv4/.test(await panel.innerText()));
await panel.locator("input[placeholder*='ignite.local']").fill("127.0.0.1");
await panel.locator("button:text('Test connection')").click();
await sleep(2500);
check("Test connection reports SSH + service", /SSH: CONNECTED/.test(await panel.innerText()) && /GCS service: CONNECTED/.test(await panel.innerText()));
await ctx.grantPermissions(["clipboard-read", "clipboard-write"]);
await panel.locator("button:text('Copy diagnostics')").click();
await sleep(800);
const clip = await page.evaluate(() => navigator.clipboard.readText());
check("Copy diagnostics has no token", clip.includes("Subsystems:") && !clip.includes("token=test") && !/\btest\b.*token/i.test(clip), `${clip.split("\n").length} lines`);
await page.screenshot({ path: `${shots}/3-connections-panel.png`, fullPage: true });

// ---- Explicit simulator switch
await panel.locator("button:text('Switch to simulator…')").click();
await page.locator(".modal input").fill("SIM");
await page.locator(".modal button:text('Confirm')").click();
let simOk = false;
for (let i = 0; i < 20 && !simOk; i++) { await sleep(500); simOk = (await page.locator(".source").innerText()) === "SIMULATED"; }
check("simulator only after explicit switch, clearly labelled", simOk && await page.locator(".sim-banner").isVisible());
await page.click("nav.tabs >> text=Fly");
await sleep(2500);
check("commands enabled on simulator with fresh heartbeat", !(await page.locator(".actions button:text-is('Arm')").isDisabled()));

// ---- Backend dies: UI stays, commands disabled, drafts kept
backend.kill();
let down = false;
for (let i = 0; i < 30 && !down; i++) { await sleep(500); down = (await toastTexts()).some((t) => /GCS backend unreachable/.test(t)); }
check("backend loss raises a notice (UI not blocked)", down && await page.locator("nav.tabs").isVisible());
check("flight commands disabled while backend unreachable", await page.locator(".actions button:text-is('Arm')").isDisabled(), await page.locator(".actions .notice").innerText().catch(() => ""));
await page.screenshot({ path: `${shots}/4-backend-down.png` });
await page.click("nav.tabs >> text=Plan");
await sleep(500);
await page.click("button:text('+ Waypoints')");
await page.mouse.click(box.x + box.width * 0.3, box.y + box.height * 0.7);
await sleep(1200);
const sync = await page.locator(".sync-state").innerText();
check("edit during outage saved in browser, marked not synced", /not synced/.test(sync), sync.replace(/\n/g, " | ").slice(0, 160));
const nItems = (await page.locator("h4:has-text('Mission items')").innerText()).match(/\((\d+)\)/)[1];

// ---- Backend back (restart = new session): WS reconnects with backoff, draft syncs
startBackend();
let back = false;
for (let i = 0; i < 40 && !back; i++) { await sleep(500); back = (await toastTexts()).some((t) => /backend reconnected/i.test(t)); }
check("backend recovery detected and announced", back, (await toastTexts()).join(" // ").slice(0, 160));
await sleep(2500);
const sync2 = await page.locator(".sync-state").innerText();
check("draft synced after recovery", /synced \d/.test(sync2), sync2.split("\n")[1]);
await page.reload();
await sleep(3000);
const n2 = (await page.locator("h4:has-text('Mission items')").innerText()).match(/\((\d+)\)/)[1];
check("mission edits survive outage + reload", n2 === nItems, `${nItems} -> ${n2}`);
const ev = await (await fetch(base + "/api/events?limit=300", { headers: { "X-GCS-Token": "test" } })).json();
check("restart replays no flight command", !ev.some((e) => e.category === "command"));
check("no page errors", errors.length === 0, errors.join(" ; ").slice(0, 200));
fake.kill();
backend.kill();
await browser.close();
console.log(results.join("\n"));
console.log(`screenshots: ${shots}`);
process.exit(results.some((r) => r.startsWith("FAIL")) ? 1 : 0);
