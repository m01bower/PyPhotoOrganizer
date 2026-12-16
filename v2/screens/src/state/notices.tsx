/**
 * Short messages at the bottom of the window: what just happened (with Undo), and why something
 * cannot be done right now. Controls are never greyed out (repository UI rule), so a control that
 * cannot act explains itself here when clicked.
 */
import { createContext, useCallback, useContext, useMemo, useRef, useState, type ReactNode } from "react";
import { ApiCallError } from "../api/client";

export type Tone = "info" | "done" | "warn" | "error";
export interface Notice {
  id: number;
  text: string;
  tone: Tone;
  action?: { label: string; run: () => void };
}

interface NoticeApi {
  notify: (text: string, tone?: Tone, action?: Notice["action"]) => void;
  /** Explain a failed call in plain words. */
  fail: (e: unknown, doing?: string) => void;
  dismiss: (id: number) => void;
  notices: Notice[];
}

const NoticeContext = createContext<NoticeApi | null>(null);

export function NoticeProvider({ children }: { children: ReactNode }) {
  const [notices, setNotices] = useState<Notice[]>([]);
  const next = useRef(1);

  const dismiss = useCallback((id: number) => setNotices((n) => n.filter((x) => x.id !== id)), []);

  const notify = useCallback(
    (text: string, tone: Tone = "info", action?: Notice["action"]) => {
      const id = next.current++;
      setNotices((n) => [...n.slice(-2), { id, text, tone, action }]);
      setTimeout(() => dismiss(id), action ? 9000 : 5000);
    },
    [dismiss],
  );

  const fail = useCallback(
    (e: unknown, doing?: string) => {
      if (e instanceof DOMException && e.name === "AbortError") return;
      const words = e instanceof ApiCallError ? e.plain : e instanceof Error ? e.message : String(e);
      notify(doing ? `${doing}: ${words}` : words, "error");
    },
    [notify],
  );

  const api = useMemo(() => ({ notify, fail, dismiss, notices }), [notify, fail, dismiss, notices]);
  return <NoticeContext.Provider value={api}>{children}</NoticeContext.Provider>;
}

export function useNotices(): NoticeApi {
  const ctx = useContext(NoticeContext);
  if (!ctx) throw new Error("useNotices needs a NoticeProvider");
  return ctx;
}

export function NoticeArea() {
  const { notices, dismiss } = useNotices();
  return (
    <div className="notices" role="status" aria-live="polite">
      {notices.map((n) => (
        <div key={n.id} className={`notice ${n.tone}`}>
          <span>{n.text}</span>
          {n.action && (
            <button
              className="link"
              onClick={() => {
                n.action?.run();
                dismiss(n.id);
              }}
            >
              {n.action.label}
            </button>
          )}
          <button className="link muted" aria-label="Close message" onClick={() => dismiss(n.id)}>
            ×
          </button>
        </div>
      ))}
    </div>
  );
}
