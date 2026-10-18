import { useCallback, useEffect, useState } from "react";
import { api, token, useLive } from "./api";
import { ConfirmProvider, ToastProvider } from "./components/Confirm";
import TopBar, { Page, PAGES } from "./components/TopBar";
import FlyPage from "./pages/FlyPage";
import { CameraPage, LogsPage, PreflightPage, SettingsPage, SystemPage } from "./pages/OtherPages";
import PlanPage from "./pages/PlanPage";
import type { Config } from "./types";

export default function App() {
  const live = useLive();
  const [config, setConfig] = useState<Config | null>(null);
  const [page, setPageRaw] = useState<Page>(() => {
    const h = decodeURIComponent(location.hash.slice(1)) as Page;
    return PAGES.includes(h) ? h : "Fly";
  });
  const setPage = (p: Page) => { setPageRaw(p); history.replaceState(null, "", `#${p}`); };
  const reload = useCallback(() => { api<Config>("/api/config").then(setConfig).catch(() => undefined); }, []);
  useEffect(() => { reload(); }, [reload]);
  useEffect(() => { if (live.ws === "open" && !config) reload(); }, [live.ws, config, reload]);

  if (!token || live.ws === "unauthorized") {
    return (
      <div className="center-msg">
        <h2>AeroTHON GCS</h2>
        <p>Open the address printed by the backend, including <code>?token=…</code>.</p>
        <p className="muted">The token protects the API on your Wi-Fi. It is set as GCS_TOKEN in GCS/.env on the Pi.</p>
      </div>
    );
  }

  const sim = live.status?.source === "SIMULATED";
  return (
    <ToastProvider>
      <ConfirmProvider>
        <div className={`app ${sim ? "is-sim" : ""} src-bg-${live.status?.source ?? "none"}`}>
          <TopBar live={live} page={page} setPage={setPage} />
          <main>
            {page === "Fly" && <FlyPage live={live} config={config} />}
            {page === "Plan" && <PlanPage live={live} config={config} />}
            {page === "Camera" && <CameraPage live={live} />}
            {page === "Preflight" && <PreflightPage live={live} config={config} />}
            {page === "System" && <SystemPage live={live} config={config} />}
            {page === "Logs" && <LogsPage live={live} />}
            {page === "Settings" && <SettingsPage config={config} reload={reload} />}
          </main>
          {sim && <div className="sim-banner">SIMULATED DATA · not from the real aircraft</div>}
        </div>
      </ConfirmProvider>
    </ToastProvider>
  );
}
