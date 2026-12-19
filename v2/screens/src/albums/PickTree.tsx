/**
 * The one tree picker (CC-071): Move to album folder… and Add to album… show their albums and folders as the
 * left panel shows them, a tree that starts closed (the top level only) and opens with the ▸ / ▾ arrow
 * beside each line that holds more. Each line is a big target: click it to choose it, double-click to
 * choose it and go (Move here, Add). The caller gives the lines in tree order (each line followed by the
 * lines inside it, a deeper `depth`) and keeps which lines are open, so it can load a line's insides when
 * it opens (a folder-tree album's folders).
 */
import { ChevronDown, ChevronRight } from "lucide-react";
import { useCallback, useMemo, useState, type ReactNode } from "react";

export interface PickNode {
  key: string;
  depth: number;
  label: string;
  /** Has lines inside it: the arrow opens and closes them. */
  hasChildren: boolean;
  icon?: ReactNode;
  /** Shown at the right end of the line: a count, "All 3 in", "Can't take photos". */
  note?: ReactNode;
  /** Words after the name, such as "(you are here)". */
  after?: ReactNode;
  /** Shown greyed; clicking it still calls onPick (the caller says why it can't be chosen). */
  muted?: boolean;
  title?: string;
}

/** Which lines are open; the tree starts with only `initial` open (none: the top level only). */
export function useOpenLines(initial: string[] = []) {
  const [opened, setOpened] = useState<Set<string>>(() => new Set(initial));
  const toggle = useCallback(
    (key: string) =>
      setOpened((s) => {
        const n = new Set(s);
        if (n.has(key)) n.delete(key);
        else n.add(key);
        return n;
      }),
    [],
  );
  return { opened, toggle, setOpened };
}

/** The lines shown: a line inside a closed line is hidden. */
export function visibleLines(nodes: PickNode[], opened: Set<string>): PickNode[] {
  const out: PickNode[] = [];
  let hiddenBelow: number | null = null;
  for (const n of nodes) {
    if (hiddenBelow !== null) {
      if (n.depth > hiddenBelow) continue;
      hiddenBelow = null;
    }
    out.push(n);
    if (n.hasChildren && !opened.has(n.key)) hiddenBelow = n.depth;
  }
  return out;
}

export function PickTree({ nodes, label, picked, opened, onToggle, onPick, onConfirm }: {
  nodes: PickNode[];
  /** The tree's name for screen readers: "Folders to move to", "Albums". */
  label: string;
  picked: string | null;
  opened: Set<string>;
  onToggle: (key: string) => void;
  onPick: (key: string) => void;
  /** Double-click: choose this line and go. */
  onConfirm?: (key: string) => void;
}) {
  const lines = useMemo(() => visibleLines(nodes, opened), [nodes, opened]);
  return (
    <ul className="pick-tree" role="tree" aria-label={label}>
      {lines.map((n) => {
        const open = opened.has(n.key);
        const on = picked === n.key;
        return (
          <li key={n.key} role="treeitem" aria-level={n.depth + 1} aria-selected={on} aria-expanded={n.hasChildren ? open : undefined} className="pick-line" style={{ paddingLeft: n.depth * 22 }}>
            {n.hasChildren ? (
              <button className="pick-arrow" aria-label={`${open ? "Close" : "Open"} ${n.label}`} aria-expanded={open} onClick={() => onToggle(n.key)}>
                {open ? <ChevronDown size={20} aria-hidden="true" /> : <ChevronRight size={20} aria-hidden="true" />}
              </button>
            ) : (
              <span className="pick-arrow" aria-hidden="true" />
            )}
            <button
              className={`pick-row${on ? " on" : ""}${n.muted ? " muted-line" : ""}`}
              aria-pressed={on}
              title={n.title}
              onClick={() => onPick(n.key)}
              onDoubleClick={() => onConfirm?.(n.key)}
            >
              {n.icon}
              <span className="pick-name">{n.label}</span>
              {n.after}
              {n.note !== undefined && <span className="pick-note">{n.note}</span>}
            </button>
          </li>
        );
      })}
    </ul>
  );
}
