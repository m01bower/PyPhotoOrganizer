/**
 * Messages, and Undo as in Word (operator, 2026-12-18: "the undo popup box is becoming annoying, it
 * covers the app ... Maybe we have like Word an undo keystroke or icon and not use popups").
 *
 * - A change that can be taken back (notify(text, tone, { label: "Undo", run })) goes on the undo
 *   history (state/undo.ts). The Undo button in the top bar and Ctrl+Z take back the newest change,
 *   then the one before it. No message carries an Undo button.
 * - What just happened ("done" and "info", and the words of a change) shows in one slim status line
 *   in the top bar, in the space kept for it, so it never covers the photos. One line at a time: the
 *   newest takes its place. It fades after about 4 s (8 s when it has a button such as "Show
 *   folder", to reach it); under the pointer it waits. While a window covers the top bar, the line
 *   shows at the bottom of the window instead, with an Undo link when the change can be undone.
 * - Warnings and errors show one at a time at the bottom, with a big ×: a warning goes after about
 *   6 s, an error stays until closed (the ×, a click on it, or Esc).
 * - Controls are never greyed out (repository UI rule): a control that cannot act explains itself
 *   with a message when clicked.
 * - Ctrl+Z takes back the newest change unless the key is meant for something else: a text field
 *   (its own typing undo), a control that keeps its own keys, Settings/Help/the keys window, or a
 *   window with an undo of its own (OWN_UNDO in keyScope.ts: compare, Waiting for approval, the editor).
 */
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { Undo2, X } from "lucide-react";
import { ApiCallError } from "../api/client";
import { keepsOwnKeys, ownsUndo, topWindowOpen } from "./keyScope";
import { UndoHistory } from "./undo";

export type Tone = "info" | "done" | "warn" | "error";
export interface Notice {
  id: number;
  text: string;
  tone: Tone;
  /** A button other than Undo ("Show folder"); Undo goes to the undo history instead. */
  action?: { label: string; run: () => void };
  /** Messages with the same key replace one another. */
  key?: string;
  /** The change can be taken back with Undo or Ctrl+Z. */
  undoable?: boolean;
}

export interface NotifyOptions {
  /** Messages with the same key replace one another; undo entries with the same key too. */
  key?: string;
  /** Said once and worth reading (where deleted photos now go): shown with the warnings, not replaced by the next line. */
  attention?: boolean;
}

/** The status line: about 4 s. */
export const STATUS_MS = 4000;
/** How long a message shows, in ms; null: until closed. */
export function noticeTime(n: Pick<Notice, "tone" | "action">): number | null {
  if (n.tone === "error") return null;
  if (n.action) return 8000;
  return n.tone === "warn" ? 6000 : STATUS_MS;
}

/** What the Undo button says when there is nothing to take back. */
export const NOTHING_TO_UNDO =
  "Nothing to undo yet. Changes you make here (marks, dates, albums, deleting) can be taken back with Undo or Ctrl+Z, newest first.";

interface NoticeApi {
  notify: (text: string, tone?: Tone, action?: Notice["action"], options?: NotifyOptions) => void;
  /** Explain a failed call in plain words. */
  fail: (e: unknown, doing?: string) => void;
  dismiss: (id: number) => void;
  /** Hold a message while the pointer is on it; release starts its time again. */
  hold: (id: number, held: boolean) => void;
  /** The messages showing: the status line, then the warning or error. */
  notices: Notice[];
  status: Notice | null;
  alert: Notice | null;
  /** Take back the newest change (the Undo button, Ctrl+Z). */
  undo: () => Promise<void>;
  /** What Undo will take back, or null. */
  undoNext: string | null;
  /** A screen took back its own change: drop the undo entries with this key. */
  forgetUndo: (key: string) => void;
  /** The top bar's place for the status line. */
  statusSlot: HTMLElement | null;
  setStatusSlot: (el: HTMLElement | null) => void;
}

const NoticeContext = createContext<NoticeApi | null>(null);

function isTyping(t: EventTarget | null): boolean {
  const el = t as HTMLElement | null;
  return !!el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.tagName === "SELECT" || el.isContentEditable === true);
}

export function NoticeProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<Notice | null>(null);
  const [alert, setAlert] = useState<Notice | null>(null);
  const [statusSlot, setStatusSlot] = useState<HTMLElement | null>(null);
  const history = useRef(new UndoHistory()).current;
  const [undoNext, setUndoNext] = useState<string | null>(null);
  const next = useRef(1);
  const timers = useRef(new Map<number, ReturnType<typeof setTimeout>>());
  const live = useRef<{ status: Notice | null; alert: Notice | null }>({ status: null, alert: null });

  useEffect(() => history.subscribe(() => setUndoNext(history.newest?.text ?? null)), [history]);

  const stopTimer = useCallback((id: number) => {
    const t = timers.current.get(id);
    if (t !== undefined) clearTimeout(t);
    timers.current.delete(id);
  }, []);

  const put = useCallback((slot: "status" | "alert", n: Notice | null) => {
    live.current = { ...live.current, [slot]: n };
    (slot === "status" ? setStatus : setAlert)(n);
  }, []);

  const dismiss = useCallback(
    (id: number) => {
      stopTimer(id);
      if (live.current.status?.id === id) put("status", null);
      if (live.current.alert?.id === id) put("alert", null);
    },
    [stopTimer, put],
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
      const undoable = action?.label === "Undo";
      if (undoable) history.push(text, action.run, options?.key);
      const slot = tone === "warn" || tone === "error" || options?.attention ? "alert" : "status";
      const old = live.current[slot];
      if (old) stopTimer(old.id);
      const notice: Notice = { id: next.current++, text, tone, action: undoable ? undefined : action, key: options?.key, undoable };
      put(slot, notice);
      startTimer(notice);
    },
    [history, stopTimer, startTimer, put],
  );

  const hold = useCallback(
    (id: number, held: boolean) => {
      if (held) return stopTimer(id);
      const n = [live.current.status, live.current.alert].find((x) => x?.id === id);
      if (!n) return;
      // A new id starts the fade again from the beginning.
      const again = { ...n, id: next.current++ };
      put(n === live.current.status ? "status" : "alert", again);
      startTimer(again);
    },
    [stopTimer, startTimer, put],
  );

  const fail = useCallback(
    (e: unknown, doing?: string) => {
      if (e instanceof DOMException && e.name === "AbortError") return;
      const words = e instanceof ApiCallError ? e.plain : e instanceof Error ? e.message : String(e);
      notify(doing ? `${doing}: ${words}` : words, "error");
    },
    [notify],
  );

  const undo = useCallback(async () => {
    const outcome = await history.undo();
    if (outcome.kind === "empty") notify(NOTHING_TO_UNDO, "info");
    else if (outcome.kind === "failed") fail(outcome.error, `Could not undo "${outcome.entry.text}"`);
    else notify(`Undone: ${outcome.entry.text}`, "done");
  }, [history, notify, fail]);

  const forgetUndo = useCallback((key: string) => history.forget(key), [history]);

  // Ctrl+Z, anywhere a window or field does not keep the key for an undo of its own. Listened for
  // first (capture), because several windows stop every key from reaching the grid underneath.
  const undoRef = useRef(undo);
  undoRef.current = undo;
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.defaultPrevented || !(e.ctrlKey || e.metaKey) || e.altKey || e.shiftKey || e.key.toLowerCase() !== "z") return;
      if (isTyping(e.target) || keepsOwnKeys(e) || topWindowOpen() || ownsUndo()) return;
      e.preventDefault();
      e.stopPropagation();
      void undoRef.current();
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, []);

  // Esc closes an error (which otherwise stays); the key still does its usual work.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      const a = live.current.alert;
      if (a?.tone === "error") dismiss(a.id);
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [dismiss]);

  useEffect(() => {
    const all = timers.current;
    return () => {
      all.forEach((t) => clearTimeout(t));
      all.clear();
    };
  }, []);

  const api = useMemo(
    () => ({
      notify,
      fail,
      dismiss,
      hold,
      notices: [status, alert].filter((n): n is Notice => n !== null),
      status,
      alert,
      undo,
      undoNext,
      forgetUndo,
      statusSlot,
      setStatusSlot,
    }),
    [notify, fail, dismiss, hold, status, alert, undo, undoNext, forgetUndo, statusSlot],
  );
  return <NoticeContext.Provider value={api}>{children}</NoticeContext.Provider>;
}

export function useNotices(): NoticeApi {
  const ctx = useContext(NoticeContext);
  if (!ctx) throw new Error("useNotices needs a NoticeProvider");
  return ctx;
}

/** The Undo button in the top bar: names what it will take back; with nothing to undo it says so. */
export function UndoButton() {
  const { undo, undoNext } = useNotices();
  return (
    <button
      type="button"
      className="top-icon top-undo"
      aria-label="Undo"
      title={undoNext ? `Undo: ${undoNext} (Ctrl+Z)` : "Undo (Ctrl+Z): nothing to undo yet"}
      onClick={() => void undo()}
    >
      <Undo2 size={15} aria-hidden="true" />
      <span className="top-undo-word">Undo</span>
    </button>
  );
}

/** The space in the top bar kept for the status line, so the line never covers anything. */
export function StatusSlot() {
  const { setStatusSlot } = useNotices();
  return <div className="status-slot" ref={setStatusSlot} />;
}

/** True when a window covers the top bar's status line (the line then shows at the bottom). */
function slotCovered(slot: HTMLElement): boolean {
  if (!slot.isConnected) return true;
  const r = slot.getBoundingClientRect();
  if (!r.width || typeof document.elementFromPoint !== "function") return false;
  const hit = document.elementFromPoint(r.left + Math.min(8, r.width / 2), r.top + r.height / 2);
  const bar = slot.closest(".topbar") ?? slot;
  return !!hit && !bar.contains(hit);
}

function StatusLine({ n, floating }: { n: Notice; floating: boolean }) {
  const { dismiss, hold, undo } = useNotices();
  const ms = noticeTime(n);
  return (
    <div
      className={`notice status-line ${n.tone}${floating ? " floating" : ""}`}
      style={ms ? { animationDuration: `${ms}ms` } : undefined}
      onMouseEnter={() => hold(n.id, true)}
      onMouseLeave={() => hold(n.id, false)}
    >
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
      {floating && n.undoable && (
        <button className="link" title="Undo (Ctrl+Z)" onClick={() => void undo()}>
          Undo
        </button>
      )}
    </div>
  );
}

export function NoticeArea() {
  const { status, alert, dismiss, hold, statusSlot } = useNotices();
  const inSlot = status && statusSlot && !slotCovered(statusSlot);
  return (
    <>
      {inSlot && statusSlot && createPortal(
        <div role="status" aria-live="polite" className="status-in-bar">
          <StatusLine key={status.id} n={status} floating={false} />
        </div>,
        statusSlot,
      )}
      <div className="notices" role={inSlot ? undefined : "status"} aria-live="polite">
        {status && !inSlot && <StatusLine key={status.id} n={status} floating={!!statusSlot} />}
        {alert && (
          <div
            key={alert.id}
            className={`notice alert ${alert.tone}`}
            role={alert.tone === "error" ? "alert" : undefined}
            title={alert.tone === "error" ? "Click to close (Esc)" : undefined}
            onMouseEnter={() => hold(alert.id, true)}
            onMouseLeave={() => hold(alert.id, false)}
            onClick={alert.tone === "error" ? () => dismiss(alert.id) : undefined}
          >
            <span>{alert.text}</span>
            {alert.action && (
              <button
                className="link"
                onClick={(e) => {
                  e.stopPropagation();
                  alert.action?.run();
                  dismiss(alert.id);
                }}
              >
                {alert.action.label}
              </button>
            )}
            <button
              className="notice-close"
              aria-label="Close message"
              title="Close"
              onClick={(e) => {
                e.stopPropagation();
                dismiss(alert.id);
              }}
            >
              <X size={22} aria-hidden="true" />
            </button>
          </div>
        )}
      </div>
    </>
  );
}
