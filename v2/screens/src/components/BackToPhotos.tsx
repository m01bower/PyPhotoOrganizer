/**
 * "← Back to photos": the same button, in the same place (the top left), on every window that
 * covers the photo grid (operator, 2026-12-16: "there is no obvious way back"). The × at the top
 * right stays as well. With `esc`, Esc does the same, unless a dialog, popover or the large view
 * is open over the window or the key is typed into a field; windows whose own keys already use
 * Esc leave it off.
 */
import { ArrowLeft } from "lucide-react";
import { useEffect, useRef } from "react";
import { windowOver } from "../state/keyScope";

function isTyping(t: EventTarget | null): boolean {
  const el = t as HTMLElement | null;
  return !!el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.tagName === "SELECT" || el.isContentEditable);
}

export function BackToPhotos({ onBack, label = "Back to photos", esc = false, escHint = esc }: {
  onBack: () => void;
  /** Only when the window was opened from another window, such as "Back to albums". */
  label?: string;
  /** Esc goes back too (for windows with no Esc of their own). */
  esc?: boolean;
  /** Show the Esc key on the button (the window's own Esc already goes back). */
  escHint?: boolean;
}) {
  const button = useRef<HTMLButtonElement>(null);
  const back = useRef(onBack);
  back.current = onBack;
  useEffect(() => {
    if (!esc) return;
    const key = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || e.defaultPrevented || isTyping(e.target)) return;
      if (windowOver(button.current)) return;
      e.preventDefault();
      back.current();
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [esc]);
  return (
    <button type="button" ref={button} className="btn back-to-photos" onClick={onBack}>
      <ArrowLeft size={20} aria-hidden="true" />
      {label}
      {escHint && <span className="kbd">Esc</span>}
    </button>
  );
}
