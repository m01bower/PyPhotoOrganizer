/**
 * Short messages at the bottom of the window: what just happened (with Undo), and why something
 * cannot be done right now. Controls are never greyed out (repository UI rule), so a control that
 * cannot act explains itself here when clicked.
 *
 * They never pile up: a message the same as one showing (the same words, the same key, or another
 * Undo) takes its place and starts its time again, so pressing D five times shows one message.
 * At most two show at once; the oldest goes first. Plain confirmations go after about 2.5 s
 * (longer words get a little more time to read), warnings and messages with a button (Undo) after
 * about 6 s, errors stay until clicked or Esc. A message under the pointer waits.
 */
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { X } from "lucide-react";
import { ApiCallError } from "../api/client";

export type Tone = "info" | "done" | "warn" | "error";
export interface Notice {
  id: number;
  text: string;
  tone: Tone;
  action?: { label: string; run: () => void };
  /** Messages with the same key replace one another. */
  key?: string;
}

export interface NotifyOptions {
  /** Messages with the same key replace one another (e.g. every change of a mark). */
  key?: string;
}

/** How many messages show at once. */
export const MAX_NOTICES = 2;
/** How long a message shows, in ms; null: until clicked or Esc. */
export function noticeTime(n: Pick<Notice, "text" | "tone" | "action">): number | null {
  if (n.tone === "error") return null;
  if (n.action || n.tone === "warn") return 6000;
  // About 2.5 s; a long explanation gets time to be read (at most 6 s).
  return Math.max(2500, Math.min(6000, 800 + n.text.length * 25));
}

/** Whether a new message takes the place of one showing instead of stacking under it. */
function sameKind(a: Notice, b: Omit<Notice, "id">): boolean {
  if (a.text === b.text) return true;
  if (a.key && a.key === b.key) return true;
  // Only the last change can be undone, so one Undo message is enough.
  return a.action?.label === "Undo" && b.action?.label === "Undo";
}

interface NoticeApi {
  notify: (text: string, tone?: Tone, action?: Notice["action"], options?: NotifyOptions) => void;
  /** Explain a failed call in plain words. */
  fail: (e: unknown, doing?: string) => void;
  dismiss: (id: number) => void;
  /** Hold a message while the pointer is on it; release starts its time again. */
  hold: (id: number, held: boolean) => void;
  notices: Notice[];
}

const NoticeContext = createContext<NoticeApi | null>(null);

export function NoticeProvider({ children }: { children: ReactNode }) {
  const [notices, setNotices] = useState<Notice[]>([]);
  const next = useRef(1);
  const timers = useRef(new Map<number, ReturnType<typeof setTimeout>>());
  const live = useRef<Notice[]>([]);

  const stopTimer = useCallback((id: number) => {
    const t = timers.current.get(id);
    if (t !== undefined) clearTimeout(t);
    timers.current.delete(id);
  }, []);

  const update = useCallback((fn: (n: Notice[]) => Notice[]) => {
    live.current = fn(live.current);
    setNotices(live.current);
  }, []);

  const dismiss = useCallback(
    (id: number) => {
      stopTimer(id);
      update((n) => n.filter((x) => x.id !== id));
    },
    [stopTimer, update],
  );

  const startTimer = useCallback(
    (n: Notice) => {
      stopTimer(n.id);
      const ms = noticeTime(n);
      if (ms !== null) timers.current.set(n.id, setTimeout(() => dismiss(n.id), ms));
    },
    [stopTimer, dismiss],
  );

  const notify = useCallback(
    (text: string, tone: Tone = "info", action?: Notice["action"], options?: NotifyOptions) => {
      const fresh = { text, tone, action, key: options?.key };
      const same = live.current.find((x) => sameKind(x, fresh));
      const notice: Notice = { id: same ? same.id : next.current++, ...fresh };
      const rest = live.current.filter((x) => x.id !== notice.id);
      const dropped = rest.slice(0, Math.max(0, rest.length - (MAX_NOTICES - 1)));
      dropped.forEach((x) => stopTimer(x.id));
      update(() => [...rest.slice(dropped.length), notice]);
      startTimer(notice);
    },
    [stopTimer, startTimer, update],
  );

  const hold = useCallback(
    (id: number, held: boolean) => {
      if (held) return stopTimer(id);
      const n = live.current.find((x) => x.id === id);
      if (n) startTimer(n);
    },
    [stopTimer, startTimer],
  );

  // Esc closes the errors (which otherwise stay); the key still does its usual work.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      const errors = live.current.filter((x) => x.tone === "error");
      if (errors.length) update((n) => n.filter((x) => x.tone !== "error"));
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [update]);

  useEffect(() => {
    const all = timers.current;
    return () => {
      all.forEach((t) => clearTimeout(t));
      all.clear();
    };
  }, []);

  const fail = useCallback(
    (e: unknown, doing?: string) => {
      if (e instanceof DOMException && e.name === "AbortError") return;
      const words = e instanceof ApiCallError ? e.plain : e instanceof Error ? e.message : String(e);
      notify(doing ? `${doing}: ${words}` : words, "error");
    },
    [notify],
  );

  const api = useMemo(() => ({ notify, fail, dismiss, hold, notices }), [notify, fail, dismiss, hold, notices]);
  return <NoticeContext.Provider value={api}>{children}</NoticeContext.Provider>;
}

export function useNotices(): NoticeApi {
  const ctx = useContext(NoticeContext);
  if (!ctx) throw new Error("useNotices needs a NoticeProvider");
  return ctx;
}

export function NoticeArea() {
  const { notices, dismiss, hold } = useNotices();
  return (
    <div className="notices" role="status" aria-live="polite">
      {notices.map((n) => (
        <div
          key={n.id}
          className={`notice ${n.tone}`}
          title={n.tone === "error" ? "Click to close (Esc)" : undefined}
          onMouseEnter={() => hold(n.id, true)}
          onMouseLeave={() => hold(n.id, false)}
          onClick={n.tone === "error" ? () => dismiss(n.id) : undefined}
        >
          <span>{n.text}</span>
          {n.action && (
            <button
              className="link"
              onClick={(e) => {
                e.stopPropagation();
                n.action?.run();
                dismiss(n.id);
              }}
            >
              {n.action.label}
            </button>
          )}
          <button
            className="link muted"
            aria-label="Close message"
            onClick={(e) => {
              e.stopPropagation();
              dismiss(n.id);
            }}
          >
            <X size={14} aria-hidden="true" />
          </button>
        </div>
      ))}
    </div>
  );
}
