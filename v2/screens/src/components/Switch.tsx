/**
 * The one switch of the app (operator, 2026-12-16: "usually they have a blue when on"). On: an
 * accent-blue track with a white knob on the right; off: a neutral grey track with the knob on the
 * left; a focus ring from the keyboard. Its look is `.switch` in styles.css, with the
 * --switch-on and --switch-off tokens of each theme.
 */
import type { ReactNode } from "react";

export function Switch({ on, label, icon, note, onToggle, className }: {
  on: boolean;
  label: ReactNode;
  /** A small line icon before the label (the album editor's lock and pin). */
  icon?: ReactNode;
  note?: ReactNode;
  onToggle: () => void;
  className?: string;
}) {
  return (
    <div className={`switch-row${className ? ` ${className}` : ""}`}>
      <button
        type="button"
        role="switch"
        aria-checked={on}
        aria-label={typeof label === "string" ? label : undefined}
        className={`switch${on ? " on" : ""}`}
        onClick={onToggle}
      >
        <span className="switch-knob" />
      </button>
      <span className="switch-text">
        <span className="switch-label">
          {icon}
          {label}
        </span>
        {note && <span className="muted small">{note}</span>}
      </span>
    </div>
  );
}
