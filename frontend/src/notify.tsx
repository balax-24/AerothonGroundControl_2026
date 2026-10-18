import { createContext, ReactNode, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";

/*
  One notification manager for the whole app.
  - Toasts slide into the bottom-right corner. Errors stay until resolved or dismissed;
    warnings auto-dismiss after 12 s, info/success after 6 s (paused while hovered or focused).
  - Notices are keyed (subsystem + error category). Repeats update the existing toast and
    increase its count instead of stacking new ones.
  - A dismissed notice stays hidden for the rest of that failure episode (its count still
    updates in the connection panel); recovery always shows a short success toast.
  - Connection dialogs are non-blocking: the rest of the GCS stays usable behind them.
*/

export type Severity = "error" | "warning" | "info" | "success";

export interface NoticeAction {
  label: string;
  /** "retry" shows a spinner and disables the button while it runs */
  kind?: "retry" | "primary" | "default";
  run: () => unknown | Promise<unknown>;
}

export interface NoticeInput {
  key: string;
  severity: Severity;
  title: string;
  message: string;
  actions?: NoticeAction[];
  details?: string;
  persistent?: boolean;
}

export interface Notice extends NoticeInput {
  id: number;
  count: number;
  createdAt: number;
  updatedAt: number;
  hidden: boolean;
  leaving: boolean;
  busy: boolean;
  showDetails: boolean;
}

export interface DialogInput {
  key: string;
  severity: Severity;
  title: string;
  message: string;
  causes?: string[];
  actions: NoticeAction[];
}

interface Api {
  notify: (n: NoticeInput) => void;
  resolve: (key: string, success?: { title: string; message: string }) => void;
  dismiss: (key: string) => void;
  setBusy: (key: string, busy: boolean) => void;
  showDialog: (d: DialogInput) => void;
  closeDialog: (key: string) => void;
  notices: Notice[];
  isActive: (key: string) => boolean;
}

const Ctx = createContext<Api | null>(null);
const AUTO_MS: Record<Severity, number> = { error: 0, warning: 12000, info: 6000, success: 6000 };
const ICON: Record<Severity, string> = { error: "✕", warning: "!", info: "i", success: "✓" };
let seq = 1;

export function NotificationProvider({ children }: { children: ReactNode }) {
  const [notices, setNotices] = useState<Notice[]>([]);
  const [dialogs, setDialogs] = useState<DialogInput[]>([]);
  const [busyDialog, setBusyDialog] = useState<string | null>(null);
  const timers = useRef(new Map<string, number>());
  const paused = useRef(new Set<string>());
  const noticesRef = useRef<Notice[]>([]);
  noticesRef.current = notices;

  const remove = useCallback((key: string) => {
    setNotices((ns) => ns.map((n) => (n.key === key ? { ...n, leaving: true } : n)));
    window.setTimeout(() => setNotices((ns) => ns.filter((n) => !(n.key === key && n.leaving))), 260);
    const t = timers.current.get(key);
    if (t) window.clearTimeout(t);
    timers.current.delete(key);
  }, []);

  const arm = useCallback((key: string, severity: Severity, persistent?: boolean) => {
    const old = timers.current.get(key);
    if (old) window.clearTimeout(old);
    timers.current.delete(key);
    const ms = persistent ? 0 : AUTO_MS[severity];
    if (!ms) return;
    const tick = () => {
      if (paused.current.has(key)) { timers.current.set(key, window.setTimeout(tick, 1000)); return; }
      setNotices((ns) => ns.map((n) => (n.key === key ? { ...n, hidden: true, leaving: true } : n)));
      window.setTimeout(() => setNotices((ns) => ns.filter((n) => !(n.key === key && n.leaving))), 260);
      timers.current.delete(key);
    };
    timers.current.set(key, window.setTimeout(tick, ms));
  }, []);

  const notify = useCallback((n: NoticeInput) => {
    const now = Date.now();
    setNotices((ns) => {
      const i = ns.findIndex((x) => x.key === n.key && !x.leaving);
      if (i >= 0) {
        const cur = ns[i];
        const next = [...ns];
        next[i] = { ...cur, ...n, id: cur.id, count: cur.count + 1, updatedAt: now, hidden: cur.hidden, busy: cur.busy, leaving: false, showDetails: cur.showDetails };
        return next;
      }
      return [...ns.slice(-6), { ...n, id: seq++, count: 1, createdAt: now, updatedAt: now, hidden: false, leaving: false, busy: false, showDetails: false }];
    });
    const existing = noticesRef.current.find((x) => x.key === n.key && !x.leaving);
    if (!existing || !existing.hidden) arm(n.key, n.severity, n.persistent ?? n.severity === "error");
  }, [arm]);

  const resolve = useCallback((key: string, success?: { title: string; message: string }) => {
    const had = noticesRef.current.some((x) => x.key === key && !x.leaving);
    if (had) remove(key);
    setDialogs((ds) => ds.filter((d) => d.key !== key));
    if (had && success) notify({ key: `${key}:recovered`, severity: "success", title: success.title, message: success.message });
  }, [notify, remove]);

  const dismiss = useCallback((key: string) => {
    // Hidden, not forgotten: automatic retries continue and recovery still shows a success toast.
    const n = noticesRef.current.find((x) => x.key === key);
    if (n && (n.severity === "error" || n.severity === "warning") && !key.startsWith("msg:")) {
      setNotices((ns) => ns.map((x) => (x.key === key ? { ...x, hidden: true } : x)));
      const t = timers.current.get(key);
      if (t) window.clearTimeout(t);
      timers.current.delete(key);
    } else remove(key);
  }, [remove]);

  const setBusy = useCallback((key: string, busy: boolean) => {
    setNotices((ns) => ns.map((x) => (x.key === key ? { ...x, busy } : x)));
  }, []);

  const showDialog = useCallback((d: DialogInput) => {
    setDialogs((ds) => (ds.some((x) => x.key === d.key) ? ds.map((x) => (x.key === d.key ? d : x)) : [...ds, d]));
  }, []);
  const closeDialog = useCallback((key: string) => setDialogs((ds) => ds.filter((d) => d.key !== key)), []);
  const isActive = useCallback((key: string) => noticesRef.current.some((x) => x.key === key && !x.leaving), []);

  useEffect(() => () => { timers.current.forEach((t) => window.clearTimeout(t)); timers.current.clear(); }, []);

  const api = useMemo<Api>(() => ({ notify, resolve, dismiss, setBusy, showDialog, closeDialog, notices, isActive }),
    [notify, resolve, dismiss, setBusy, showDialog, closeDialog, notices, isActive]);

  const runAction = async (key: string, a: NoticeAction, fromDialog = false) => {
    if (a.kind === "retry") { setBusy(key, true); if (fromDialog) setBusyDialog(key); }
    try { await a.run(); } finally {
      if (a.kind === "retry") { setBusy(key, false); if (fromDialog) setBusyDialog(null); }
    }
  };

  const visible = notices.filter((n) => !n.hidden || n.leaving);
  const dialog = dialogs[0];
  const dialogBusy = dialog && (busyDialog === dialog.key || notices.some((n) => n.key === dialog.key && n.busy));

  return (
    <Ctx.Provider value={api}>
      {children}
      {dialog && (
        <div className={`conn-dialog sev-${dialog.severity}`} role="alertdialog" aria-modal="false" aria-labelledby="conn-dialog-title"
          aria-describedby="conn-dialog-msg" onKeyDown={(e) => e.key === "Escape" && closeDialog(dialog.key)}>
          <div className="conn-dialog-head">
            <span className={`sev-icon sev-${dialog.severity}`} aria-hidden="true">{ICON[dialog.severity]}</span>
            <h3 id="conn-dialog-title">{dialog.title}</h3>
            {dialogs.length > 1 && <span className="small muted">+{dialogs.length - 1} more</span>}
          </div>
          <p id="conn-dialog-msg">{dialog.message}</p>
          {dialog.causes && dialog.causes.length > 0 && (
            <>
              <div className="small muted">Likely causes</div>
              <ul className="causes">{dialog.causes.slice(0, 4).map((c) => <li key={c}>{c}</li>)}</ul>
            </>
          )}
          <div className="row wrap gap end">
            {dialog.actions.map((a) => (
              <button key={a.label} className={a.kind === "retry" || a.kind === "primary" ? "btn-primary" : ""}
                disabled={a.kind === "retry" && !!dialogBusy} aria-busy={a.kind === "retry" && !!dialogBusy}
                onClick={() => runAction(dialog.key, a, true)}>
                {a.kind === "retry" && dialogBusy ? <><span className="spinner" aria-hidden="true" /> Retrying…</> : a.label}
              </button>
            ))}
            <button onClick={() => closeDialog(dialog.key)}>Dismiss</button>
          </div>
        </div>
      )}
      <div className="toast-region" aria-label="Notifications">
        {visible.map((n) => (
          <div key={n.id} className={`toast2 sev-${n.severity} ${n.leaving ? "leaving" : ""}`}
            role={n.severity === "error" ? "alert" : "status"} aria-live={n.severity === "error" ? "assertive" : "polite"}
            tabIndex={-1}
            onMouseEnter={() => paused.current.add(n.key)} onMouseLeave={() => paused.current.delete(n.key)}
            onFocus={() => paused.current.add(n.key)} onBlur={() => paused.current.delete(n.key)}
            onKeyDown={(e) => { if (e.key === "Escape") dismiss(n.key); }}>
            <span className={`sev-icon sev-${n.severity}`} aria-hidden="true">{ICON[n.severity]}</span>
            <div className="toast2-body">
              <div className="toast2-title">
                <span className="visually-hidden">{n.severity}: </span>{n.title}
                {n.count > 1 && <span className="count" title="Times this happened">×{n.count}</span>}
              </div>
              {n.message && <div className="toast2-msg">{n.message}</div>}
              {n.showDetails && n.details && <pre className="toast2-details">{n.details}</pre>}
              {(n.actions?.length || n.details) && (
                <div className="row wrap gap toast2-actions">
                  {n.actions?.map((a) => (
                    <button key={a.label} className={a.kind === "retry" ? "btn-primary" : ""} disabled={a.kind === "retry" && n.busy}
                      aria-busy={a.kind === "retry" && n.busy} onClick={() => runAction(n.key, a)}>
                      {a.kind === "retry" && n.busy ? <><span className="spinner" aria-hidden="true" /> Retrying…</> : a.label}
                    </button>
                  ))}
                  {n.details && (
                    <button aria-expanded={n.showDetails}
                      onClick={() => setNotices((ns) => ns.map((x) => (x.key === n.key ? { ...x, showDetails: !x.showDetails } : x)))}>
                      {n.showDetails ? "Hide details" : "Details"}
                    </button>
                  )}
                </div>
              )}
            </div>
            <button className="toast2-close" aria-label={`Dismiss notification: ${n.title}`} onClick={() => dismiss(n.key)}>×</button>
          </div>
        ))}
      </div>
    </Ctx.Provider>
  );
}

export function useNotify(): Api {
  const c = useContext(Ctx);
  if (!c) throw new Error("useNotify outside NotificationProvider");
  return c;
}

/** Simple one-line messages (button results). Same manager, deduplicated by text. */
export function useToast() {
  const c = useContext(Ctx);
  return useCallback((kind: "ok" | "err" | "info", text: string) => {
    if (!c) return;
    const severity: Severity = kind === "ok" ? "success" : kind === "err" ? "warning" : "info";
    c.notify({ key: `msg:${kind}:${text}`, severity, title: text, message: "", persistent: false });
  }, [c]);
}
