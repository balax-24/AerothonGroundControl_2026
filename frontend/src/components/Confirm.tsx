import { createContext, ReactNode, useCallback, useContext, useState } from "react";

export interface ConfirmOptions {
  title: string;
  body?: ReactNode;
  /** If set, the operator must type this word to enable the confirm button. */
  typed?: string;
  confirmLabel?: string;
  danger?: boolean;
}

type Pending = ConfirmOptions & { resolve: (ok: boolean) => void };
const Ctx = createContext<(o: ConfirmOptions) => Promise<boolean>>(async () => false);

export function ConfirmProvider({ children }: { children: ReactNode }) {
  const [pending, setPending] = useState<Pending | null>(null);
  const [text, setText] = useState("");
  const ask = useCallback((o: ConfirmOptions) => new Promise<boolean>((resolve) => { setText(""); setPending({ ...o, resolve }); }), []);
  const close = (ok: boolean) => { pending?.resolve(ok); setPending(null); };
  const ready = !pending?.typed || text.trim().toUpperCase() === pending.typed.toUpperCase();
  return (
    <Ctx.Provider value={ask}>
      {children}
      {pending && (
        <div className="modal-back" onKeyDown={(e) => e.key === "Escape" && close(false)}>
          <div className={`modal ${pending.danger ? "danger" : ""}`} role="dialog" aria-modal="true">
            <h3>{pending.title}</h3>
            {pending.body && <div className="modal-body">{pending.body}</div>}
            {pending.typed && (
              <label className="typed">
                Type <b>{pending.typed}</b> to confirm
                <input autoFocus value={text} onChange={(e) => setText(e.target.value)}
                  onKeyDown={(e) => e.key === "Enter" && ready && close(true)} />
              </label>
            )}
            <div className="row end">
              <button onClick={() => close(false)}>Cancel</button>
              <button className={pending.danger ? "btn-danger" : "btn-primary"} disabled={!ready} onClick={() => close(true)} autoFocus={!pending.typed}>
                {pending.confirmLabel ?? "Confirm"}
              </button>
            </div>
          </div>
        </div>
      )}
    </Ctx.Provider>
  );
}

export const useConfirm = () => useContext(Ctx);

// Lightweight toast notifications
type Toast = { id: number; kind: "ok" | "err" | "info"; text: string };
const ToastCtx = createContext<(kind: Toast["kind"], text: string) => void>(() => undefined);

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const push = useCallback((kind: Toast["kind"], text: string) => {
    const id = Date.now() + Math.random();
    setToasts((t) => [...t.slice(-4), { id, kind, text }]);
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), kind === "err" ? 8000 : 4000);
  }, []);
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div className="toasts">
        {toasts.map((t) => <div key={t.id} className={`toast ${t.kind}`} onClick={() => setToasts((x) => x.filter((y) => y.id !== t.id))}>{t.text}</div>)}
      </div>
    </ToastCtx.Provider>
  );
}

export const useToast = () => useContext(ToastCtx);
