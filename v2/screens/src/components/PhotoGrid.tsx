/**
 * The virtual photo grid (Spec 7, Grid): only the rows in view are drawn, and each group's photos
 * are fetched page by page as its rows come into view. Group headings fold on click and select the
 * whole group with their tick box. Three sizes: small, medium (default), large.
 */
import { useVirtualizer } from "@tanstack/react-virtual";
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type MouseEvent, type ReactNode } from "react";
import type { ImageSize } from "../api/types";
import { photoStore, usePhotoStoreVersion } from "../state/photoStore";
import type { Selection } from "../state/selection";
import type { GridData, GridGroup } from "../state/useGridData";
import { ChevronDown, ChevronRight } from "lucide-react";
import { PhotoCell } from "./PhotoCell";

const WEEKDAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];

/** A day heading's words with its weekday: "Friday 14 June 2019" (other headings as they are). */
export function headingWords(g: GridGroup): string {
  const key = g.keys[g.keys.length - 1] ?? "";
  const m = /^(\d{4})-(\d\d)-(\d\d)$/.exec(key);
  if (!m || WEEKDAYS.some((w) => g.label.startsWith(w))) return g.label;
  const day = new Date(Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3]))).getUTCDay();
  return `${WEEKDAYS[day]} ${g.label}`;
}

export type GridSize = "small" | "medium" | "large";
export const GRID_SIZES: GridSize[] = ["small", "medium", "large"];
export const CELL_WIDTH: Record<GridSize, number> = { small: 130, medium: 190, large: 290 };
const THUMB: Record<GridSize, ImageSize> = { small: "small", medium: "medium", large: "large" };
const GAP = 6;
const PAD = 12;
const HEADER_H = 42;

type Row =
  | { kind: "header"; group: GridGroup; folded: boolean }
  | { kind: "photos"; group: GridGroup; index: number };

interface Props {
  data: GridData;
  size: GridSize;
  selection: Selection;
  /** Marks on the photos (View › Marks: On photos or Hidden). */
  showMarks?: boolean;
  folded: Set<string>;
  grouped: boolean;
  onPhotoClick: (id: number, e: MouseEvent) => void;
  onOpen: (id: number) => void;
  onContextMenu?: (id: number, e: MouseEvent) => void;
  onFold: (key: string) => void;
  onSelectGroup: (group: GridGroup, on: boolean) => void;
  onColumns?: (cols: number) => void;
  /** Width and height to assume before the grid is measured (tests). */
  initialRect?: { width: number; height: number };
  /** What the grid shows when the view has no photo (a fresh start, a view with none). */
  emptyState?: ReactNode;
  /** Photos can be dragged onto an album or a folder in the left panel (CC-073: each cell is the drag source). */
  draggablePhotos?: boolean;
  /** Shown above the photos in the same scrolling area (an album's folder tiles, as in a file manager). */
  lead?: ReactNode;
}

export function buildRows(groups: GridGroup[], folded: Set<string>, cols: number, grouped: boolean): Row[] {
  const rows: Row[] = [];
  let hiddenBelow: number | null = null; // a folded heading hides deeper headings until one at its level
  for (const g of groups) {
    if (hiddenBelow !== null) {
      if (g.level > hiddenBelow) continue;
      hiddenBelow = null;
    }
    const isFolded = folded.has(g.key);
    if (grouped) rows.push({ kind: "header", group: g, folded: isFolded });
    if (isFolded) {
      hiddenBelow = g.level;
      continue;
    }
    if (!g.leaf) continue;
    const n = Math.ceil(g.count / cols);
    for (let i = 0; i < n; i++) rows.push({ kind: "photos", group: g, index: i });
  }
  return rows;
}

export function PhotoGrid(props: Props) {
  const { data, size, selection, folded, grouped, onPhotoClick, onOpen, onContextMenu, onFold, onSelectGroup, onColumns, showMarks = true, emptyState, lead, draggablePhotos = false } = props;
  usePhotoStoreVersion();
  const parentRef = useRef<HTMLDivElement>(null);
  const leadRef = useRef<HTMLDivElement>(null);
  const [leadH, setLeadH] = useState(0);
  useLayoutEffect(() => {
    const el = leadRef.current;
    if (!el) {
      setLeadH(0);
      return;
    }
    const measure = () => setLeadH(el.offsetHeight);
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => ro.disconnect();
  }, [lead !== undefined && lead !== null]);
  const [width, setWidth] = useState(props.initialRect?.width ?? 1000);

  useLayoutEffect(() => {
    const el = parentRef.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => {
      if (el.clientWidth) setWidth(el.clientWidth);
    });
    ro.observe(el);
    if (el.clientWidth) setWidth(el.clientWidth);
    return () => ro.disconnect();
  }, []);

  const inner = Math.max(100, width - PAD * 2);
  const cols = Math.max(1, Math.floor((inner + GAP) / (CELL_WIDTH[size] + GAP)));
  const cellW = (inner - GAP * (cols - 1)) / cols;
  const cellH = Math.round(cellW * 0.72);
  useEffect(() => {
    onColumns?.(cols);
  }, [cols, onColumns]);

  const rows = useMemo(() => buildRows(data.groups, folded, cols, grouped), [data.groups, folded, cols, grouped]);

  const virtualizer = useVirtualizer({
    count: rows.length,
    getScrollElement: () => parentRef.current,
    estimateSize: (i) => (rows[i]?.kind === "header" ? HEADER_H + GAP : cellH + GAP),
    overscan: 3,
    scrollMargin: leadH,
    initialRect: props.initialRect ?? { width: 1000, height: 800 },
  });
  useEffect(() => {
    virtualizer.measure();
  }, [cellH, virtualizer]);

  const items = virtualizer.getVirtualItems();

  // Fetch the photos of the rows in view (and a little beyond).
  useEffect(() => {
    for (const v of items) {
      const row = rows[v.index];
      if (row?.kind === "photos") data.ensure(row.group.key, (row.index + 3) * cols);
    }
  }, [items, rows, cols, data]);

  // Keep the focused photo in view (arrow keys, and the photo last seen in the large view or the editor
  // when it closes). The grid scrolls only when that photo is off the screen. A photo whose row is not
  // loaded yet is looked for again as the photos come, once, so the grid never fights the person's scrolling.
  const sought = useRef<number | null>(null);
  useEffect(() => {
    const focus = selection.focus;
    if (focus === null) {
      sought.current = null;
      return;
    }
    if (sought.current === focus) return;
    for (let i = 0; i < rows.length; i++) {
      const row = rows[i];
      if (row.kind !== "photos") continue;
      const ids = data.photosOf(row.group.key)?.ids ?? [];
      const at = ids.indexOf(focus);
      if (at >= row.index * cols && at < (row.index + 1) * cols) {
        sought.current = focus;
        virtualizer.scrollToIndex(i, { align: "auto" });
        return;
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selection.focus, rows, data.version]);

  const none = !data.groups.length || data.total === 0 || data.groups.every((g) => g.count === 0);
  const empty =
    data.loading && none
      ? "Loading photos…"
      : none
        ? data.error
          ? "The photos could not be loaded."
          : (emptyState ?? "No photos match this filter.")
        : null;

  return (
    <div ref={parentRef} className="grid-scroll" role="grid" aria-label="Photos" aria-rowcount={rows.length}>
      {lead != null && (
        <div ref={leadRef} className="grid-lead">
          {lead}
        </div>
      )}
      {empty && (typeof empty === "string" ? <div className="grid-empty muted">{empty}</div> : empty)}
      <div style={{ height: virtualizer.getTotalSize(), position: "relative" }}>
        {items.map((v) => {
          const row = rows[v.index];
          const style = { position: "absolute" as const, top: v.start - leadH, left: PAD, right: PAD, height: v.size - GAP };
          if (row.kind === "header") {
            const g = row.group;
            const ids = data.photosOf(g.key)?.ids ?? [];
            const allSelected = g.count > 0 && (!!selection.every || (ids.length === g.count && ids.every((id) => selection.ids.has(id))));
            return (
              <div key={`h${g.key}`} style={style} className={`group-head level-${g.level}`} role="row">
                <button className="group-fold" aria-expanded={!row.folded} onClick={() => onFold(g.key)}>
                  <span className="chev">{row.folded ? <ChevronRight size={18} aria-hidden="true" /> : <ChevronDown size={18} aria-hidden="true" />}</span>
                  <span className="group-label">{headingWords(g)}</span>
                  {g.place && <span className="group-place">{g.place}</span>}
                </button>
                <span className="muted">
                  {g.count} photo{g.count === 1 ? "" : "s"}
                </span>
                <input
                  type="checkbox"
                  aria-label={`Select every photo in ${g.label}`}
                  checked={allSelected}
                  onChange={(e) => onSelectGroup(g, e.target.checked)}
                />
              </div>
            );
          }
          const ids = data.photosOf(row.group.key)?.ids ?? [];
          const start = row.index * cols;
          const end = Math.min(start + cols, row.group.count);
          const cells = [];
          for (let i = start; i < end; i++) {
            const id = ids[i];
            cells.push(
              id === undefined ? (
                <div key={`p${i}`} className="cell loading" style={{ width: cellW }} />
              ) : (
                <div key={id} style={{ width: cellW, height: cellH }}>
                  <PhotoCell
                    photo={photoStore.get(id)}
                    photoId={id}
                    size={THUMB[size]}
                    selected={selection.ids.has(id)}
                    focused={selection.focus === id}
                    showMarks={showMarks}
                    onClick={onPhotoClick}
                    onDoubleClick={onOpen}
                    onContextMenu={onContextMenu}
                    draggable={draggablePhotos}
                  />
                </div>
              ),
            );
          }
          return (
            <div key={`r${row.group.key}:${row.index}`} style={{ ...style, display: "flex", gap: GAP }} role="row">
              {cells}
            </div>
          );
        })}
      </div>
    </div>
  );
}
