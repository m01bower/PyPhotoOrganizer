/**
 * The boxed, folding section used by the sidebar, the details panel and the filter window
 * (Spec 7, Layout): a box with a shaded heading; clicking the heading folds or unfolds it,
 * and a folded section can show a one-line summary in its heading. The fold is remembered.
 */
import { useEffect, useState, type ReactNode } from "react";

const STORE = "pyphoto.folds";

/** The remembered folds, by id (also the sidebar's folding lines: Review › Needs review, Trash). */
export function readFolds(): Record<string, boolean> {
  try {
    return JSON.parse(localStorage.getItem(STORE) ?? "{}");
  } catch {
    return {};
  }
}

export function saveFold(id: string, open: boolean): void {
  try {
    const all = readFolds();
    all[id] = open;
    localStorage.setItem(STORE, JSON.stringify(all));
  } catch {
    /* not kept */
  }
}

interface Props {
  id?: string;
  title: ReactNode;
  icon?: ReactNode;
  summary?: ReactNode;
  defaultOpen?: boolean;
  /** Open or folded by a rule (details panel); applied when it changes, then the operator's clicks win. */
  open?: boolean;
  onToggle?: (open: boolean) => void;
  actions?: ReactNode;
  className?: string;
  children?: ReactNode;
}

export function Section({ id, title, icon, summary, defaultOpen = true, open, onToggle, actions, className, children }: Props) {
  const [ownOpen, setOwnOpen] = useState<boolean>(() => {
    if (id) {
      const kept = readFolds()[id];
      if (typeof kept === "boolean") return kept;
    }
    return defaultOpen;
  });
  // A rule-driven state (open) applies when it changes; the operator's click wins after that.
  useEffect(() => {
    if (open !== undefined) setOwnOpen(open);
  }, [open]);
  const isOpen = ownOpen;
  const toggle = () => {
    const next = !isOpen;
    setOwnOpen(next);
    if (id) saveFold(id, next);
    onToggle?.(next);
  };
  return (
    <section className={`box${isOpen ? " open" : ""}${className ? ` ${className}` : ""}`}>
      <div className="box-head">
        <button className="box-toggle" aria-expanded={isOpen} onClick={toggle}>
          <span className="chev" aria-hidden="true">{isOpen ? "⌄" : "›"}</span>
          {icon && <span className="box-icon">{icon}</span>}
          <span className="box-title">{title}</span>
        </button>
        {summary !== undefined && <span className="box-summary">{summary}</span>}
        {actions}
      </div>
      {isOpen && children !== undefined && <div className="box-body">{children}</div>}
    </section>
  );
}
