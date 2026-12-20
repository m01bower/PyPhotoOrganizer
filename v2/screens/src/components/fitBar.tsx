/**
 * A bar of buttons kept to ONE row at any width (the tool bar under the photos, the large view's bottom bar):
 * the buttons that don't fit go behind a "More" button, which opens a plain menu with the same words and keys.
 *
 * useFitBar measures the row itself (the real middle pane, not the window), so it follows the panels being shown,
 * hidden or dragged wider. The buttons used least go first (`byUse`, most used first) and are last in the menu;
 * those that stay keep their order, so a button is always in the same place beside the same neighbours. The
 * widths come from a hidden copy of every button (FitGhost), so a button behind More is measured too.
 */
import { MoreHorizontal } from "lucide-react";
import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { pageZoom } from "../state/pageZoom";

/** The buttons that go behind More, most used first: none when all fit in `room`, else as few as it takes. */
export function behindMore(byUse: string[], widths: Record<string, number>, room: number, moreWidth: number): string[] {
  const total = byUse.reduce((n, k) => n + (widths[k] ?? 0), 0);
  if (total <= room) return [];
  let used = moreWidth;
  let shown = 0;
  while (shown < byUse.length && used + (widths[byUse[shown]] ?? 0) <= room) used += widths[byUse[shown++]] ?? 0;
  return byUse.slice(shown);
}

const MORE = "\u0000more";

export function useFitBar(byUse: string[]) {
  const [hidden, setHidden] = useState<string[]>([]);
  const row = useRef<HTMLDivElement | null>(null);
  const ghost = useRef<HTMLDivElement | null>(null);
  const keys = byUse.join("\u001f");
  const measure = useCallback(() => {
    const room = row.current?.clientWidth ?? 0;
    if (!room || !ghost.current) return; // not drawn yet: every button stays
    const widths: Record<string, number> = {};
    for (const el of ghost.current.children) {
      const space = getComputedStyle(el);
      widths[(el as HTMLElement).dataset.fit ?? ""] = Math.ceil(el.getBoundingClientRect().width / pageZoom() + (parseFloat(space.marginLeft) || 0) + (parseFloat(space.marginRight) || 0));
    }
    const next = behindMore(keys.split("\u001f"), widths, room, widths[MORE] ?? 0);
    setHidden((now) => (now.join("\u001f") === next.join("\u001f") ? now : next));
  }, [keys]);
  const watch = useRef<ResizeObserver | null>(null);
  const attach = useCallback(
    (to: typeof row) => (el: HTMLDivElement | null) => {
      if (to.current && to.current !== el) watch.current?.unobserve(to.current);
      to.current = el;
      if (!el || typeof ResizeObserver === "undefined") return;
      watch.current ??= new ResizeObserver(() => latest.current());
      watch.current.observe(el); // the ghost too: its size changes when the font loads or the words change
    },
    [],
  );
  const latest = useRef(measure);
  latest.current = measure;
  const [rowRef] = useState(() => attach(row));
  const [ghostRef] = useState(() => attach(ghost));
  useLayoutEffect(measure);
  return { hidden, rowRef, ghostRef };
}

/** The hidden copy of every button the widths are measured on: no one sees, hears or clicks it. */
export function FitGhost({ ghostRef, items, className }: { ghostRef: (el: HTMLDivElement | null) => void; items: { name: string; face: ReactNode }[]; className: string }) {
  return (
    <div className="fit-ghost" ref={ghostRef} aria-hidden="true">
      {items.map((i) => (
        <span key={i.name} data-fit={i.name} className={className}>
          {i.face}
        </span>
      ))}
      <span data-fit={MORE} className={className}>
        <MoreFace />
      </span>
    </div>
  );
}

function MoreFace() {
  return (
    <>
      <MoreHorizontal size={18} aria-hidden="true" /> <span>More</span>
    </>
  );
}

export interface MoreItem {
  name: string;
  icon: ReactNode;
  keys?: string;
  run: () => void;
  tip?: string;
}

/** The More button and its menu, opening upwards; a click elsewhere or Esc closes it. */
export function MoreMenu({ items, className }: { items: MoreItem[]; className: string }) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const down = (e: MouseEvent) => {
      if (!box.current?.contains(e.target as Node)) setOpen(false);
    };
    const key = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      e.preventDefault();
      e.stopPropagation();
      setOpen(false);
    };
    document.addEventListener("mousedown", down);
    window.addEventListener("keydown", key, true);
    return () => {
      document.removeEventListener("mousedown", down);
      window.removeEventListener("keydown", key, true);
    };
  }, [open]);
  if (!items.length) return null;
  return (
    <div className="more-wrap" ref={box}>
      <button type="button" className={className} aria-haspopup="menu" aria-expanded={open} title={`More: ${items.map((i) => i.name).join(", ")}`} onClick={() => setOpen((o) => !o)}>
        <MoreFace />
      </button>
      {open && (
        <div className="popover menu-list more-menu" role="menu" aria-label="More">
          {items.map((i) => (
            <button
              key={i.name}
              type="button"
              role="menuitem"
              className="menu-item"
              title={i.tip}
              onClick={() => {
                setOpen(false);
                i.run();
              }}
            >
              <span className="more-icon">{i.icon}</span>
              <span className="menu-label">{i.name}</span>
              {i.keys && <span className="kbd">{i.keys}</span>}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
