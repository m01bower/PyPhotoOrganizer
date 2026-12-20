/** A small drop-down under its button; closes on a click outside or Esc. */
import { useEffect, useRef, type ReactNode } from "react";
import { keepsOwnKeys, windowOver } from "../state/keyScope";

export function Popover({ onClose, children, className, label }: { onClose: () => void; children: ReactNode; className?: string; label?: string }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const down = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) onClose();
    };
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !keepsOwnKeys(e) && !windowOver(ref.current)) {
        e.stopPropagation();
        onClose();
      }
    };
    // After the click that opened it.
    const t = setTimeout(() => document.addEventListener("mousedown", down), 0);
    window.addEventListener("keydown", key, true);
    return () => {
      clearTimeout(t);
      document.removeEventListener("mousedown", down);
      window.removeEventListener("keydown", key, true);
    };
  }, [onClose]);
  return (
    <div ref={ref} className={`popover${className ? ` ${className}` : ""}`} role="dialog" aria-label={label}>
      {children}
    </div>
  );
}
