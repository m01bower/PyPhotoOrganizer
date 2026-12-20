/**
 * The finished empty state of the review, similar, edit and delete screens (canvas ReviewFolders'
 * "Nothing left to check here"): in the middle of the space, a 30 px icon (a green tick when the
 * work is done), a short bold line, what it means in plain words and the buttons that lead on.
 * A screen on a library with no photos yet says so and offers Import… (useLibraryCount).
 */
import { useLibraryVersion } from "../state/changes";
import { useEffect, useState, type ReactNode } from "react";
import { Check } from "lucide-react";
import { call } from "../api/client";
import "./empty.css";

interface Props {
  /** "done": the green tick; otherwise the icon given (a lucide icon at size 30). */
  icon?: "done" | ReactNode;
  title: string;
  children?: ReactNode;
  /** The buttons that lead on. */
  actions?: ReactNode;
  label?: string;
}

export function EmptyState({ icon = "done", title, children, actions, label }: Props) {
  return (
    <div className="empty-state" role="status" aria-label={label ?? title}>
      <span className={`empty-icon${icon === "done" ? " done" : ""}`}>{icon === "done" ? <Check size={30} strokeWidth={1.6} aria-hidden="true" /> : icon}</span>
      <p className="empty-title">{title}</p>
      {children && <p className="empty-note">{children}</p>}
      {actions && <div className="empty-actions">{actions}</div>}
    </div>
  );
}

/** Run a Photo Review command (COMMAND_HOMES: "file.import", "file.import-history", "file.utilities"). */
export function runMenu(command: string): void {
  window.dispatchEvent(new CustomEvent("pyphoto:menu", { detail: command }));
}

/** How many photos the library holds (the sidebar's All photos), or null while counting or when it cannot be counted. */
export function useLibraryCount(token: unknown = 0): number | null {
  const [count, setCount] = useState<number | null>(null);
  const version = useLibraryVersion("photos");
  useEffect(() => {
    let live = true;
    call("filters/list_tree_nodes", { tree: "library", page_size: 20 })
      .then((p) => live && setCount(p.items.find((n) => n.node_ref === "library:all")?.count ?? null))
      .catch(() => live && setCount(null));
    return () => {
      live = false;
    };
  }, [token, version]);
  return count;
}
