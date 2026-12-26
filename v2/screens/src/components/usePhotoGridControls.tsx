/**
 * The controls of a photo grid, shared by the Photos tab and the photos inside an album (the Albums
 * tab), so both grids behave alike:
 * - right-click a photo: the photo menu (PhotoMenu), the one menu for one photo or many (CC-071: the text bar
 *   that came up under several chosen photos is gone; everything it had is in this menu);
 *   right-click the empty grid: the next thumbnail size;
 * - the thumbnail sizes (the size buttons, Ctrl +, Ctrl − and Ctrl 0), kept on this device;
 * - the grid keys: arrows, Space, 0–5, F, X (red X), D (dates), T (tags), Enter (title, CC-073), I (all file
 *   information, CC-073), E, U, R, C, A, N, Esc, Delete, Ctrl+A, Ctrl+P (print, CC-073), Ctrl+Z.
 * - the tool bar under the photos (CC-081, components/ToolBar.tsx): the same actions as the menu and keys, as
 *   big buttons on the chosen photos; `toolBar` for the grid to place under itself.
 * The photo screens themselves (Edit, Compare, Add to album, Delete marked, Set owner, Export) belong
 * to Photo Review; they act on the selection of the grid in front (PhotoActions).
 * A grid can add its own actions (an album's Remove from album) and its own meaning for Delete and Esc.
 */
import { useTagsOn } from "../settings/holidaysFeature";
import { spaceDown } from "./livePhoto";
import { useCallback, useRef, useState, type Dispatch, type MouseEvent, type ReactNode, type SetStateAction } from "react";
import { keepChoice, readChoice, useChoiceElsewhere } from "../state/choices";
import type { EditTool } from "../edit/EditView";
import { tookPrintKey } from "../state/keyScope";
import { call } from "../api/client";
import { combineFilters, makeFilter } from "../api/filters";
import type { ColourLabel, Filter, SortKey } from "../api/types";
import { useNotices } from "../state/notices";
import { photoStore } from "../state/photoStore";
import { EMPTY_SELECTION, clickSelect, moveFocus, selectEvery, targetIds, type Selection } from "../state/selection";
import type { Marks } from "../state/useMarks";
import { viewPhotoIds } from "../state/viewPhotos";
import { PhotoMenu, type MenuExtra } from "./Dialogs";
import { CorrectDatesDialog } from "./CorrectDates";
import { GRID_SIZES, type GridSize } from "./PhotoGrid";
import { TagDialog } from "./TagDialog";
import { TitleDialog } from "./TitleCaption";
import { FileInfoWindow } from "./FileInfoWindow";
import { PrintWindow } from "./PrintWindow";
import { PhotoToolBar } from "./ToolBar";
import { useQuickEdits } from "./DetailsPanel";
import { stackThese } from "../similar/stacks";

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
  openEdit: (back?: (last: number) => void, tool?: EditTool) => void;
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
  /** D with one photo chosen: its details panel opens the date choice (Another date, or Correct date).
   * Without it (or with several photos), Correct date… opens for the chosen photos. */
  askDates?: (id: number) => void;
  /** Enter (CC-073): the right panel (shown if it was hidden) puts the cursor in the Title of the chosen photos.
   * Without it (a grid with no right panel), the Title and caption window opens. */
  askTitle?: () => void;
}

/** An action a grid adds to the right-click menu. */
export interface GridExtra extends MenuExtra {
  icon?: ReactNode;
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
  const v = readChoice(key);
  return v === "small" || v === "medium" || v === "large" ? v : fallback;
}

export function usePhotoGridControls({ actions, selection, setSelection, order, openLargeIds, filter, sort, sizeKey = "pyphoto.gridSize", defaultSize = "medium", extras = [], onDelete, onEscape }: Options) {
  const { notify, fail } = useNotices();
  const [size, setSize] = useState<GridSize>(() => readSize(sizeKey, defaultSize));
  const [menu, setMenu] = useState<{ x: number; y: number } | null>(null);
  /** The photos Correct date… from the right-click menu acts on, while its window is open. */
  const [dating, setDating] = useState<number[] | null>(null);
  /** Tag… is open for these photos. */
  const [tagging, setTagging] = useState<number[] | null>(null);
  /** The Title and caption window is open for these photos. */
  const [titling, setTitling] = useState<number[] | null>(null);
  /** All file information is open on these photos. */
  const [infoIds, setInfoIds] = useState<number[] | null>(null);
  /** Print… is open for these photos (CC-073). */
  const [printIds, setPrintIds] = useState<number[] | null>(null);
  const cols = useRef(4);

  useChoiceElsewhere(sizeKey, () => setSize(readSize(sizeKey, defaultSize)));

  /** Ctrl +, Ctrl − and Ctrl 0 step the size; the size buttons pick one. Kept on this device. */
  const changeSize = useCallback(
    (dir: 1 | -1 | 0 | GridSize) => {
      setSize((s) => {
        const next = typeof dir === "string" ? dir : dir === 0 ? defaultSize : GRID_SIZES[Math.max(0, Math.min(2, GRID_SIZES.indexOf(s) + dir))];
        keepChoice(sizeKey, next);
        return next;
      });
    },
    [sizeKey, defaultSize],
  );

  const onPhotoClick = useCallback(
    (id: number, e: MouseEvent) => {
      setSelection((s) => clickSelect(s, id, order(), { shift: e.shiftKey, ctrl: e.ctrlKey || e.metaKey }));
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
      const several = selection.ids.size > 1 && selection.ids.has(start);
      const shown = several ? all.filter((x) => selection.ids.has(x)) : all;
      // chosen photos the grid has not loaded (Ctrl+A) are stepped through too
      const ids = several && shown.length < selection.ids.size && [...selection.ids].every((id) => photoStore.get(id)) ? [...selection.ids] : shown;
      openLargeIds(ids.length ? ids : [start], start);
    },
    [selection, order, notify, openLargeIds],
  );

  /** Ctrl+A: every photo of the view, loaded or not. Anything chosen, or another view opened, while the engine
   * answers wins over it. */
  const now = useRef({ selection, filter, sort });
  now.current = { selection, filter, sort };
  const selectAll = useCallback(async () => {
    const asked = now.current;
    const view = JSON.stringify([asked.filter, asked.sort]);
    try {
      const ids = await viewPhotoIds(asked.filter, asked.sort);
      if (now.current.selection !== asked.selection || JSON.stringify([now.current.filter, now.current.sort]) !== view) return;
      if (!ids.length) return notify("There are no photos here to choose.", "info");
      setSelection((s) => selectEvery(ids, s));
    } catch (e) {
      fail(e, "Choosing every photo");
    }
  }, [setSelection, notify, fail]);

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

  /** D, and the menu's Correct date…: one photo opens its date choice in the details panel (as Another
   * date or Correct date there); several photos, or no details panel, the Correct date… window. */
  const dates = useCallback(
    (ids: number[]) => {
      if (!ids.length) return notify("Choose a photo first, then press D for its date.");
      if (ids.length === 1 && actions.askDates) actions.askDates(ids[0]);
      else setDating(ids);
    },
    [actions, notify],
  );
  /** Enter and the menu's Title…: the right panel's Title field, or the Title and caption window. */
  const title = useCallback(
    (ids: number[]) => {
      if (!ids.length) return notify("Choose a photo first: click one in the grid, then press Enter to give it a title.");
      if (actions.askTitle) actions.askTitle();
      else setTitling(ids);
    },
    [actions, notify],
  );
  const needOne = useCallback(
    (what: string, run: (ids: number[]) => void) => (ids: number[]) => (ids.length ? run(ids) : notify(`Choose a photo first: click one in the grid, then choose ${what}.`)),
    [notify],
  );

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

  const tagsOn = useTagsOn();
  /** The grid's keys; true when the key was one of them (its default is then prevented). */
  const latest = useRef({ selection, actions, openLarge, nextIssue, changeSize, order, extras, onDelete, onEscape, setSelection, dates, needOne, title, selectAll, tagsOn });
  latest.current = { selection, actions, openLarge, nextIssue, changeSize, order, extras, onDelete, onEscape, setSelection, dates, needOne, title, selectAll, tagsOn };
  const handleKey = useCallback((e: KeyboardEvent): boolean => {
    const st = latest.current;
    const a = st.actions;
    const ctrl = e.ctrlKey || e.metaKey;
    const ids = targetIds(st.selection);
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
      else if ((e.key === "p" || e.key === "P") && !e.shiftKey && !e.altKey) {
        tookPrintKey(e);
        st.needOne("Print…", setPrintIds)(ids);
      }
      // Ctrl+Z: the app's undo history takes back the newest change (state/notices.tsx), marks included.
      else if (e.key === "a" || e.key === "A") void st.selectAll();
      else handled = false;
    } else if (e.key === "ArrowRight") select((s) => moveFocus(s, st.order(), 1, e.shiftKey));
    else if (e.key === "ArrowLeft") select((s) => moveFocus(s, st.order(), -1, e.shiftKey));
    else if (e.key === "ArrowDown") select((s) => moveFocus(s, st.order(), cols.current, e.shiftKey));
    else if (e.key === "ArrowUp") select((s) => moveFocus(s, st.order(), -cols.current, e.shiftKey));
    else if (e.key === "Escape") {
      if (st.onEscape && !st.selection.ids.size) st.onEscape();
      else select(EMPTY_SELECTION);
    } else if (e.altKey) handled = false;
    else if (e.key === "Enter") {
      // Enter on a focused button or link keeps its own meaning; on the grid it goes to the Title (CC-073)
      const t = e.target as HTMLElement | null;
      if (e.shiftKey || t?.closest?.("button, a, [role=button], [role=menuitem], [role=checkbox], [role=radio], [role=tab]")) return false;
      st.title(ids);
    }
    // Space: the large view; held on a Live Photo it plays the movement in place (CC-075)
    else if (e.key === " ") spaceDown(st.selection.focus ?? [...st.selection.ids][0], e, () => st.openLarge());
    else if (/^[0-5]$/.test(e.key)) void a.marks.setRating(ids, Number(e.key)); // every chosen photo at once, with Undo
    else if (e.key === "f" || e.key === "F") void a.marks.toggleFavourite(ids);
    else if (e.key === "x" || e.key === "X") void a.marks.toggleRedX(ids);
    else if (e.key === "d" || e.key === "D") st.dates(ids);
    else if ((e.key === "t" || e.key === "T") && st.tagsOn) st.needOne("Tag…", setTagging)(ids);
    else if (e.key === "i" || e.key === "I") st.needOne("All file information", setInfoIds)(ids);
    else if (e.key === "n" || e.key === "N") void st.nextIssue();
    else if (e.key === "e" || e.key === "E") a.openEdit();
    else if (e.key === "u" || e.key === "U") a.openUnderwater();
    else if (e.key === "r" || e.key === "R") a.rotate(ids);
    else if (e.key === "c" || e.key === "C") a.compare();
    else if (e.key === "a" || e.key === "A") a.addToAlbum();
    else handled = false;
    if (handled) e.preventDefault();
    return handled;
  }, []);

  const ctxIds = targetIds(selection);
  const quickEdit = useQuickEdits(actions.refresh);
  const toolBar = (
    <PhotoToolBar
      ids={ctxIds}
      actions={{
        quickFix: (ids) => void quickEdit("Quick Fix", ids),
        edit: () => actions.openEdit(),
        redEye: () => actions.openEdit(undefined, "red_eye"),
        straighten: () => actions.openEdit(undefined, "straighten"),
        rotate: (ids) => void quickEdit("Rotate", ids), // with Undo, as Quick edits had
        underwater: () => actions.openUnderwater(),
        title: (ids) => title(ids),
        tags: (ids) => setTagging(ids),
        dates: (ids) => dates(ids),
        addToAlbum: () => actions.addToAlbum(),
        deleteMark: (ids) => void actions.marks.toggleRedX(ids),
      }}
    />
  );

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
        correctDate: () => dates(ctxIds),
        edit: () => actions.openEdit(),
        underwater: actions.openUnderwater,
        compare: actions.compare,
        stack: () => void stackThese(ctxIds, notify, fail).then((made) => made !== null && actions.refresh(ctxIds)),
        rotate: () => actions.rotate(ctxIds),
        tag: () => setTagging(ctxIds),
        titleCaption: () => title(ctxIds),
        fileInfo: () => setInfoIds(ctxIds),
        print: () => setPrintIds(ctxIds),
        deselect: () => setSelection(EMPTY_SELECTION),
        setOwner: actions.setOwner,
        exportPhotos: actions.exportPhotos,
        more: extras,
      }}
    />
      )}
      {tagging && <TagDialog ids={tagging} onClose={() => setTagging(null)} onDone={(ids) => actions.refresh(ids)} />}
      {titling && <TitleDialog ids={titling} onClose={() => setTitling(null)} onDone={(ids) => actions.refresh(ids)} />}
      {infoIds && <FileInfoWindow ids={infoIds} onClose={() => setInfoIds(null)} />}
      {printIds && <PrintWindow ids={printIds} onClose={() => setPrintIds(null)} />}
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
    openLarge,
    nextIssue,
    handleKey,
    /** D's date choice, for the large view and other screens on these photos. */
    dates,
    openTitle: (ids: number[]) => setTitling(ids),
    openFileInfo: (ids: number[]) => setInfoIds(ids),
    /** Print… (Ctrl+P, right-click) on these photos (CC-073). */
    openPrint: (ids: number[]) => (ids.length ? setPrintIds(ids) : notify("Choose a photo first: click one in the grid, then press Ctrl+P to print it.")),
    openMenu: (x: number, y: number) => setMenu({ x, y }),
    /** Props for PhotoGrid. */
    gridProps: { size, showMarks: actions.showMarks, onPhotoClick, onContextMenu, onColumns: (c: number) => (cols.current = c) },
    /** Props for the element around the grid: right-click between photos changes the size. */
    areaProps: { onContextMenu: onAreaContextMenu },
    menu: menuElement || correctDates ? <>{menuElement}{correctDates}</>: null,
    sizeButtons,
    /** The tool bar under the photos (shown unless turned off), for the grid to place under itself. */
    toolBar,
  };
}

export type PhotoGridControls = ReturnType<typeof usePhotoGridControls>;
