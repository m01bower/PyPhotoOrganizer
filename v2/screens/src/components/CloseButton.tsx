/**
 * The close button at the top right of every window, dialog and panel (operator, 2026-12-18: "The
 * little X to close windows is weirdly small ... I am hoping 70 year olds will use this app").
 * One look everywhere: a 22px X in a 40 x 40 target, a clear hover and a focus ring (styles.css,
 * .close-btn). Small X's that mean something else (take a tag off, clear a box, remove a rule) are
 * not this button.
 */
import { X } from "lucide-react";

export function CloseButton({ onClose, label = "Close", esc = true, className }: {
  onClose: () => void;
  /** What a screen reader says; "Close" unless the window needs naming, such as "Close Settings". */
  label?: string;
  /** Esc closes this window too, so the tooltip says so. */
  esc?: boolean;
  className?: string;
}) {
  return (
    <button
      type="button"
      className={`close-btn${className ? ` ${className}` : ""}`}
      aria-label={label}
      title={esc ? "Close (Esc)" : "Close"}
      onClick={onClose}
    >
      <X size={22} strokeWidth={2.25} aria-hidden="true" />
    </button>
  );
}
