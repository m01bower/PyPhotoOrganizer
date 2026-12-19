/**
 * The controls of a photo grid, shared by the Photos tab and the photos inside an album (the Albums
 * tab), so both grids behave alike:
 * - right-click a photo: the photo menu (PhotoMenu); right-click the empty grid: the next thumbnail size;
 * - the selection bar for two or more photos, with stars and colours waiting for Apply;
 * - the thumbnail sizes (the size buttons, Ctrl +, Ctrl − and Ctrl 0), kept on this device;
 * - the grid keys: arrows, Space, 0–5, F, D, E, U, R, C, A, N, Enter, Esc, Delete, Ctrl+A, Ctrl+Z.
 * The photo screens themselves (Edit, Compare, Add to album, Delete marked, Set owner, Export) belong
 * to Photo Review; they act on the selection of the grid in front (PhotoActions).
 * A grid can add its own actions (an album's Remove from album) and its own meaning for Delete and Esc.
 */
import { useCallback, useRef, useState, type Dispatch, type MouseEvent, type ReactNode, type SetStateAction } from "react";
import { call } from "../api/client";
import { combineFilters, makeFilter } from "../api/filters";
import type { ColourLabel, Filter, SortKey } from "../api/types";
import { useNotices } from "../state/notices";
import { photoStore } from "../state/photoStore";
import { EMPTY_SELECTION, clickSelect, moveFocus, selectMany, targetIds, type Selection } from "../state/selection";
import type { Marks } from "../state/useMarks";
import type { Staged } from "./DetailsPanel";
import { PhotoMenu, type MenuExtra } from "./Dialogs";
import { CorrectDatesDialog } from "./CorrectDates";
import { GRID_SIZES, type GridSize } from "./PhotoGrid";
import { SelectionBar } from "./SelectionBar";
import { TagDialog } from "./TagDialog";

/** Every issue a photo can have: N goes to the next photo with one. */
export const ALL_ISSUES = [
  "no_date", "partial_date", "dates_disagree", "sidecar_conflict", "likely_duplicate", "similar_stack", "before_1900",
  "places_disagree", "midnight", "lone_date", "batch_stamped_time", "stale_sidecar", "sidecar_date_from_modified",
  "unset_clock", "impossible_date", "outlier", "metadata_conflict",
] as const;

/** Photo Review's photo screens, acting on the selection of the grid in front. */
export interface PhotoActions {
  marks: Marks;
  /** View › Marks: on the photos or hidden. */
  showMarks: boolean;
  addToAlbum: () => void;
  /** `back`: the grid's way back to the photo last shown when the screen closes (an album's grid). */
  openEdit: (back?: (last: number) => void) => void;
  openUnderwater: (back?: (last: number) => void) => void;
  compare: () => void;
  /** Delete marked photos…: the red-X photos, offering to mark these. */
  deleteMarked: (offerIds: number[]) => void;
  setOwner: () => void;
  exportPhotos: () => void;
  rotate: (ids: number[]) => void;
  notBuilt: (what: string) => void;
  /** Photos changed (a date, a turn): load them again. */
  refresh: (ids: number[]) => void;
  /** Buttons other screens add to the selection bar (Underwater fix). */
  selectionButton?: ReactNode;
}

/** An action a grid adds to the right-click menu and the selection bar. */
export interface GridExtra extends MenuExtra {
  icon?: ReactNode;
  /** In the right-click menu only, not on the selection bar. */
  menuOnly?: boolean;
}

interface Options {
  actions: PhotoActions;
  selection: Selection;
  setSelection: Dispatch<SetStateAction<Selection>>;
  order: () => number[];
  /** Open the large view on these photos at this one. */
  openLargeIds: (ids: number[], start: number) => void;
  /** The grid's photos and order, for N (the next photo with an issue). */
  filter: Filter | null;
  sort: SortKey[] | null;
  /** Where the thumbnail size is kept on this device, and the size before one is chosen. */
  sizeKey?: string;
  defaultSize?: GridSize;
  extras?: GridExtra[];
  /** What Delete (without Ctrl) does with the chosen photos; Delete marked photos… if not given. */
  onDelete?: (ids: number[]) => void;
  /** Esc with nothing chosen (an album goes back to the cover wall). */
  onEscape?: () => void;
}

function readSize(key: string, fallback: GridSize): GridSize {
  const v = typeof localStorage !== "undefined" ? localStorage.getItem(key) : null;
  return v === "small" || v === "medium" || v === "large" ? v : fallback;
}

export function usePhotoGridControls({ actions, selection, setSelection, order, openLargeIds, filter, sort, sizeKey = "pyphoto.gridSize", defaultSize = "medium", extras = [], onDelete, onEscape }: Options) {
  const { notify, fail } = useNotices();
  const [size, setSize] = useState<GridSize>(() => readSize(sizeKey, defaultSize));
  const [staged, setStaged] = useState<Staged>({});
  const [menu, setMenu] = useState<{ x: number; y: number } | null>(null);
  /** The photos Correct date… from the right-click menu acts on, while its window is open. */
  const [dating, setDating] = useState<number[] | null>(null);
  /** Tag… is open for these photos. */
  const [tagging, setTagging] = useState<number[] | null>(null);
  const cols = useRef(4);

  /** Ctrl +, Ctrl − and Ctrl 0 step the size; the size buttons pick one. Kept on this device. */
  const changeSize = useCallback(
    (dir: 1 | -1 | 0 | GridSize) => {
      setSize((s) => {
        const next = typeof dir === "string" ? dir : dir === 0 ? defaultSize : GRID_SIZES[Math.max(0, Math.min(2, GRID_SIZES.indexOf(s) + dir))];
        try {
          localStorage.setItem(sizeKey, next);
        } catch {
          /* not kept */
        }
        return next;
      });
    },
    [sizeKey, defaultSize],
  );

  const onPhotoClick = useCallback(
    (id: number, e: MouseEvent) => {
      setSelection((s) => clickSelect(s, id, order(), { shift: e.shiftKey, ctrl: e.ctrlKey || e.metaKey }));
      setStaged({});
    },
    [order, setSelection],
  );

  const openLarge = useCallback(
    (id?: number) => {
      const start = id ?? selection.focus ?? [...selection.ids][0];
      if (start === undefined || start === null) {
        notify("Choose a photo first: click one in the grid, then press Space.");
        return;
      }
      const all = order();
      const ids = selection.ids.size > 1 && selection.ids.has(start) ? all.filter((x) => selection.ids.has(x)) : all;
      openLargeIds(ids.length ? ids : [start], start);
    },
    [selection, order, notify, openLargeIds],
  );

  const nextIssue = useCallback(async () => {
    try {
      const withIssue = combineFilters(filter, makeFilter([{ type: "rule", kind: "issue", issues: [...ALL_ISSUES] }]));
      const page = await call("filters/list_photos", { filter: withIssue, sort, page_size: 1000 });
      if (!page.items.length) {
        notify("No photo here has an issue.", "done");
        return;
      }
      photoStore.put(page.items);
      const all = order();
      const at = selection.focus === null ? -1 : all.indexOf(selection.focus);
      const later = page.items.find((p) => all.indexOf(p.photo_id) > at && p.photo_id !== selection.focus);
      const next = (later ?? page.items[0]).photo_id;
      setSelection({ ids: new Set([next]), anchor: next, focus: next });
    } catch (e) {
      fail(e, "Next photo with an issue");
    }
  }, [filter, sort, order, selection.focus, setSelection, notify, fail]);

  const applyStaged = useCallback(async () => {
    const ids = [...selection.ids];
    if (staged.rating !== undefined) await actions.marks.setRating(ids, staged.rating);
    if (staged.colour !== undefined) await actions.marks.setColour(ids, staged.colour);
    setStaged({});
  }, [selection.ids, staged, actions.marks]);

  const onContextMenu = useCallback(
    (id: number, e: MouseEvent) => {
      e.preventDefault();
      if (!selection.ids.has(id)) setSelection(clickSelect(selection, id, order()));
      setMenu({ x: e.clientX, y: e.clientY });
    },
    [selection, setSelection, order],
  );

  /** Right-click on the grid between photos: the next thumbnail size. */
  const onAreaContextMenu = (e: MouseEvent) => {
    if ((e.target as HTMLElement).closest(".cell")) return;
    e.preventDefault();
    changeSize(size === "large" ? -1 : 1);
    notify(`Thumbnails: ${size === "large" ? "medium" : size === "small" ? "medium" : "large"} (Ctrl + and Ctrl − change the size)`);
  };

  /** The grid's keys; true when the key was one of them (its default is then prevented). */
  const latest = useRef({ selection, staged, actions, openLarge, nextIssue, applyStaged, changeSize, order, extras, onDelete, onEscape, setSelection });
  latest.current = { selection, staged, actions, openLarge, nextIssue, applyStaged, changeSize, order, extras, onDelete, onEscape, setSelection };
  const handleKey = useCallback((e: KeyboardEvent): boolean => {
    const st = latest.current;
    const a = st.actions;
    const ctrl = e.ctrlKey || e.metaKey;
    const ids = targetIds(st.selection);
    const many = st.selection.ids.size > 1;
    const select = st.setSelection;
    if (e.key === "Delete") {
      // Delete and Ctrl+Delete: never without a window that asks first
      e.preventDefault();
      if (!ctrl && st.onDelete) st.onDelete(ids);
      else a.deleteMarked(ctrl ? [] : ids);
      return true;
    }
    let handled = true;
    if (ctrl) {
      if (e.key === "+" || e.key === "=") st.changeSize(1);
      else if (e.key === "-" || e.key === "_") st.changeSize(-1);
      else if (e.key === "0") st.changeSize(0);
      // Ctrl+Z: the app's undo history takes back the newest change (state/notices.tsx), marks included.
      else if (e.key === "a" || e.key === "A") select(selectMany(st.order()));
      else handled = false;
    } else if (e.key === "ArrowRight") select((s) => moveFocus(s, st.order(), 1, e.shiftKey));
    else if (e.key === "ArrowLeft") select((s) => moveFocus(s, st.order(), -1, e.shiftKey));
    else if (e.key === "ArrowDown") select((s) => moveFocus(s, st.order(), cols.current, e.shiftKey));
    else if (e.key === "ArrowUp") select((s) => moveFocus(s, st.order(), -cols.current, e.shiftKey));
    else if (e.key === "Escape") {
      const waiting = st.staged.rating !== undefined || st.staged.colour !== undefined;
      if (st.onEscape && !st.selection.ids.size && !waiting) st.onEscape();
      else {
        select(EMPTY_SELECTION);
        setStaged({});
      }
    } else if (e.key === " ") st.openLarge();
    else if (/^[0-5]$/.test(e.key)) {
      if (many) setStaged({ ...st.staged, rating: Number(e.key) });
      else void a.marks.setRating(ids, Number(e.key));
    } else if (e.key === "f" || e.key === "F") void a.marks.toggleFavourite(ids);
    else if (e.key === "d" || e.key === "D") void a.marks.toggleRedX(ids);
    else if (e.key === "n" || e.key === "N") void st.nextIssue();
    else if (e.key === "e" || e.key === "E") a.openEdit();
    else if (e.key === "u" || e.key === "U") a.openUnderwater();
    else if (e.key === "r" || e.key === "R") a.rotate(ids);
    else if (e.key === "c" || e.key === "C") a.compare();
    else if (e.key === "a" || e.key === "A") a.addToAlbum();
    else if (e.key === "Enter" && many && (st.staged.rating !== undefined || st.staged.colour !== undefined)) void st.applyStaged();
    else handled = false;
    if (handled) e.preventDefault();
    return handled;
  }, []);

  const selectedIds = [...selection.ids];
  const ctxIds = targetIds(selection);

  const selectionBar =
    selection.ids.size >= 2 ? (
      <SelectionBar
        ids={selectedIds}
        staged={staged}
        extra={
          <>
            {actions.selectionButton}
            {extras.filter((x) => !x.menuOnly).map((x) => (
              <button key={x.label} className="btn ghost" onClick={x.run}>
                {x.icon} {x.label}
                {x.keys && <span className="kbd">{x.keys}</span>}
              </button>
            ))}
          </>
        }
        onFavourite={() => void actions.marks.toggleFavourite(selectedIds)}
        onRedX={() => void actions.marks.toggleRedX(selectedIds)}
        onAddToAlbum={actions.addToAlbum}
        onEdit={actions.openEdit}
        onCompare={actions.compare}
        onDeleteMarked={() => actions.deleteMarked(selectedIds)}
        onMore={(x, y) => setMenu({ x, y })}
        onDeselect={() => setSelection(EMPTY_SELECTION)}
        onCancelStaged={() => setStaged({})}
        onApply={() => void applyStaged()}
        onChanged={actions.refresh}
      />
    ) : null;

  const menuElement = (
    <>
      {menu && (
    <PhotoMenu
      x={menu.x}
      y={menu.y}
      count={ctxIds.length}
      photoId={ctxIds.length === 1 ? ctxIds[0] : null}
      onClose={() => setMenu(null)}
      actions={{
        setRating: (n) => void actions.marks.setRating(ctxIds, n),
        setColour: (c: ColourLabel | null) => void actions.marks.setColour(ctxIds, c),
        favourite: () => void actions.marks.toggleFavourite(ctxIds),
        redX: () => void actions.marks.toggleRedX(ctxIds),
        openLarge: () => openLarge(ctxIds[0]),
        addToAlbum: actions.addToAlbum,
        deleteMarked: () => actions.deleteMarked(ctxIds),
        notBuilt: actions.notBuilt,
        correctDate: () => setDating(ctxIds),
        edit: actions.openEdit,
        underwater: actions.openUnderwater,
        compare: actions.compare,
        rotate: () => actions.rotate(ctxIds),
        tag: () => setTagging(ctxIds),
        setOwner: actions.setOwner,
        exportPhotos: actions.exportPhotos,
        more: extras,
      }}
    />
      )}
      {tagging && <TagDialog ids={tagging} onClose={() => setTagging(null)} onDone={(ids) => actions.refresh(ids)} />}
    </>
  );

  const correctDates = dating ? <CorrectDatesDialog ids={dating} onClose={() => setDating(null)} onChanged={actions.refresh} /> : null;

  const sizeButtons = (
    <div className="seg sizes" role="group" aria-label="Thumbnail size">
      {GRID_SIZES.map((s) => (
        <button key={s} className={size === s ? "on" : ""} aria-pressed={size === s} aria-label={`${s} thumbnails`} title={`${s} thumbnails`} onClick={() => changeSize(s)}>
          <span className={`size-icon s-${s}`} />
        </button>
      ))}
    </div>
  );

  return {
    size,
    changeSize,
    staged,
    setStaged,
    openLarge,
    nextIssue,
    applyStaged,
    handleKey,
    openMenu: (x: number, y: number) => setMenu({ x, y }),
    /** Props for PhotoGrid. */
    gridProps: { size, showMarks: actions.showMarks, onPhotoClick, onContextMenu, onColumns: (c: number) => (cols.current = c) },
    /** Props for the element around the grid: right-click between photos changes the size. */
    areaProps: { onContextMenu: onAreaContextMenu },
    selectionBar,
    menu: menuElement || correctDates ? <>{menuElement}{correctDates}</>: null,
    sizeButtons,
  };
}

export type PhotoGridControls = ReturnType<typeof usePhotoGridControls>;
