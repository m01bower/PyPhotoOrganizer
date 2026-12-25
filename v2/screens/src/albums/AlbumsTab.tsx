/**
 * The Albums tab (D-44; the operator's approved mockup, frames 2 to 7 and 9). Two kinds of album:
 * hand-picked (you put photos in) and smart (fills itself from its own rules).
 * - It opens on the cover wall (CoverWall): albums grouped by what they sit in.
 * - Clicking a cover opens the album view: the album list on the left (cover, kind, count; drag an
 *   album onto another to put it inside), the photos in the middle and the album's settings on the
 *   right (AlbumPanel). A smart album's rules are THE filter bar Photos uses, above its photos;
 *   changing a rule shows "N will match, M more than now" with Save rules and Cancel.
 * - New smart album starts with an empty bar: with no rules a smart album holds every photo, exactly
 *   as All photos (D-47), and says so above its photos; each rule added narrows it. New album
 *   starts a hand-picked album. Both are named in the right panel and made by Create.
 * - Esc or "All albums" goes back to the cover wall.
 * - The photos inside an album have every control of the Photos grid (usePhotoGridControls): right-click
 *   (the one menu, for one photo or many), the keys, sizes, marks, the large view and Edit. In a hand-picked album Remove from
 *   album is added, and Delete asks to take the photos out of the album (they stay in the archive); a smart
 *   album's photos come from its rules, so it has none.
 * - The right panel always shows the album: this screen is for setting an album up, not for browsing.
 *   A photo's details show there only when asked for (right-click › Details, or D for its date), under "Photo details"
 *   with a big "Back to album"; Esc goes back too. Opening another album shows the album again.
 *   After any change the photos and the count load again: a photo that no longer matches a smart album's
 *   rules leaves it.
 * Album changes save at once (no Write step); what reaches the photo files is still decided by
 * Settings › Features › Write into files, as everywhere else.
 */
import { ArrowLeft, Check, ChevronDown, ChevronRight, Filter as FilterIcon, FolderInput, ImagePlus, ImageUp, Info, Lock, PanelTop, Pin, Plus, SquareMinus, Upload } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState, type DragEvent, type ReactNode } from "react";
import { call } from "../api/client";
import { groupPhotoIds } from "../state/groupIds";
import { findTarget, putInAlbum } from "./putIn";
import { takeOutOfAlbum } from "./takeOut";
import { makeFilter } from "../api/filters";
import type { AlbumDetail, AlbumNode, Filter, GroupLevel, SortKey } from "../api/types";
import type { GridGroup } from "../state/useGridData";
import { DetailsPanel } from "../components/DetailsPanel";
import { DRAG_PHOTOS, FolderTreeRows, albumFolderFilter, photoDragProps, useAlbumFolders } from "./FolderTree";
import { FolderPath, FolderTiles, ViewSwitch, useFolderAlbum } from "./FolderView";
import { Modal } from "../components/Dialogs";
import { FilterBar } from "../components/FilterBar";
import { FilterWindow } from "../components/FilterWindow";
import { PhotoGrid } from "../components/PhotoGrid";
import { Popover } from "../components/Popover";
import { usePhotoGridControls, type GridExtra, type PhotoActions } from "../components/usePhotoGridControls";
import { useAskBeforeUndo, useNotices } from "../state/notices";
import { EMPTY_SELECTION, targetIds, type Selection } from "../state/selection";
import { useGridData } from "../state/useGridData";
import { useMarks } from "../state/useMarks";
import { useSelectionPrune } from "../state/useSelectionPrune";
import { useAsk } from "../state/useAsk";
import { AlbumPanel, type NewAlbumForm } from "./AlbumPanel";
import { CoverWall, EmptyAlbums } from "./CoverWall";
import { undoTreeChange } from "./albumUndo";
import { AlbumThumb, useCovers } from "./covers";
import { KIND_WORDS } from "./icons";
import { InReviewNote } from "../components/InReviewNote";
import { nameProblem } from "./NewAlbumDialog";
import { SORTS, albumPhotosFilter, allPhotosFilter, hasRules, loadAlbums, photoWords, sortChoice } from "./tree";
import "./albumsTab.css";
import { keepsOwnKeys, windowOver } from "../state/keyScope";
import { useGroupFolds } from "../state/useGroupFolds";
import { GroupFoldButtons } from "../components/GroupFoldButtons";

export type AlbumsStart = { kind: "wall" } | { kind: "album"; id: number } | { kind: "new"; smart: boolean };

/** Drag data: an album being moved, or photos being put into an album. */
export const DRAG_ALBUM = "application/x-pyphoto-album";
export { DRAG_PHOTOS };

/** A filter that matches no photo: the cover wall, and a new hand-picked album. */
const NOTHING: Filter = makeFilter([{ type: "rule", kind: "photo_ids", photo_ids: [] }]);

function isTyping(t: EventTarget | null): boolean {
  const el = t as HTMLElement | null;
  return !!el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.tagName === "SELECT" || el.isContentEditable);
}

const NO_FOLDS = new Set<string>();
const same = (a: Filter | null, b: Filter | null) => JSON.stringify(a?.root.items ?? []) === JSON.stringify(b?.root.items ?? []);
/** A smart album with no rules holds every photo (D-47): its grid is All photos. */
const ALL_PHOTOS: Filter = allPhotosFilter();

export function AlbumsTab({ start = { kind: "wall" }, onChanged, onOpenLarge, onOpenInPhotos, photosFilter = null, tools, actions, refreshToken = 0, onSelection }: {
  start?: AlbumsStart;
  /** Albums changed: the sidebar and grid show it. */
  onChanged: () => void;
  /** The large view; back (when given) runs with the photo it was on as it closes. */
  onOpenLarge: (ids: number[], start: number, back?: (last: number) => void) => void;
  /** Photo Review's photo screens (Edit, Compare, Add to album…), acting on the album's chosen photos. */
  actions?: PhotoActions;
  /** Changes after any change to photos (a red X, a date, stars): the photos and the count load again. */
  refreshToken?: number;
  /** The chosen photos in the album, for Photo Review's photo screens; null on the cover wall. */
  onSelection?: (s: Selection | null) => void;
  /** Open in Photos: the album's photos in the Photos grid (a smart album's rules go into its filter bar). */
  onOpenInPhotos: (album: AlbumDetail, filter: Filter) => void;
  /** The search in Photos, offered as a start for a new smart album. */
  photosFilter?: Filter | null;
  /** Buttons Photo Review adds to the cover wall (Export to a photo frame…). */
  tools?: ReactNode;
}) {
  useAskBeforeUndo(); // CC-098: Ctrl+Z asks first here
  const { notify, fail } = useNotices();
  const [albums, setAlbums] = useState<AlbumNode[] | null>(null);
  const [mode, setMode] = useState<AlbumsStart>(start);
  const [detail, setDetail] = useState<AlbumDetail | null>(null);
  const [draft, setDraft] = useState<Filter | null>(null);
  const [converting, setConverting] = useState(false);
  const [form, setForm] = useState<NewAlbumForm>({ name: "", parent: null, people: [], protect: false, pin: false, groupBy: [] });
  const [sortKey, setSortKey] = useState<string | null>(null);
  const [sortOpen, setSortOpen] = useState(false);
  const [selection, setSelection] = useState<Selection>(EMPTY_SELECTION);
  const [filterWindow, setFilterWindow] = useState(false);
  const [dropOn, setDropOn] = useState<string | null>(null);
  const [asking, setAsking] = useState<number[] | null>(null);
  /** The chosen photos' details in the right panel, only when asked for (right-click › Details, or D). */
  const [showDetails, setShowDetails] = useState(false);
  /** D (Dates) with one photo: the details show and open the date choice. */
  const datesAsk = useAsk(selection);
  /** Enter (CC-073): the photo details open with the cursor in the Title. */
  const titleAsk = useAsk(selection);
  /** Opening an album again: its groups start as its "When opened" choice says (CC-071). */
  const [entered, setEntered] = useState(0);
  /** Folder-tree albums whose folders show under them in the album list (CC-067); opening one opens it. */
  const [treeOpen, setTreeOpen] = useState<Set<number>>(new Set());
  /** A folder clicked in another album's tree: shown once that album is open. */
  const pendingFolder = useRef<string | null>(null);
  const pressed = useRef<number | null>(null);
  const nameRef = useRef<HTMLInputElement>(null);

  const reload = useCallback(async () => {
    try {
      setAlbums(await loadAlbums());
    } catch (e) {
      fail(e, "Albums");
      setAlbums([]);
    }
  }, [fail]);
  useEffect(() => void reload(), [reload]);

  const albumId = mode.kind === "album" ? mode.id : null;
  const loadDetail = useCallback(
    async (id: number) => {
      try {
        const d = await call("albums/get_album", { album_id: id });
        setDetail(d);
        return d;
      } catch (e) {
        fail(e, "Album");
        setMode({ kind: "wall" });
        return null;
      }
    },
    [fail],
  );
  useEffect(() => {
    setSelection(EMPTY_SELECTION);
    setShowDetails(false);
    setConverting(false);
    setSortKey(null);
    if (albumId === null) {
      setDetail(null);
      return;
    }
    void loadDetail(albumId).then((d) => d && setDraft(d.rules));
  }, [albumId, loadDetail]);

  // A new album starts empty, with the name field waiting.
  const newKind = mode.kind === "new" ? (mode.smart ? "smart" : "hand") : null;
  useEffect(() => {
    if (!newKind) return;
    setDraft(null);
    setSelection(EMPTY_SELECTION);
    setShowDetails(false);
    setSortKey(null);
    setForm({ name: "", parent: null, people: [], protect: false, pin: false, groupBy: [] });
    setTimeout(() => nameRef.current?.focus(), 0);
  }, [newKind]);

  const isNew = mode.kind === "new";
  const smart = isNew ? mode.smart : detail?.membership === "filter" || converting;
  const changed = !isNew && !converting && smart && !same(draft, detail?.rules ?? null);
  const sort = sortChoice(sortKey ? SORTS.find((s) => s.key === sortKey)?.sort : detail?.sort, smart);
  /** The rules of a smart album whose photos in Needs review are shown too (InReviewNote): the view only, until another
   * album or other rules are shown; the album itself still leaves them out. */
  const [withReview, setWithReview] = useState<Filter | null>(null);
  const gridFilter = useMemo<Filter>(() => {
    if (smart) return !hasRules(draft) ? ALL_PHOTOS : draft === withReview ? { ...draft, include_in_review: true } : draft;
    if (isNew || !detail) return NOTHING;
    return albumPhotosFilter(detail, null);
  }, [smart, draft, withReview, isNew, detail]);
  // A folder-tree album (CC-067): its folders, where you are in them, and Folders or List.
  const reloadGrid = useRef<() => void>(() => undefined);
  const afterFolders = useCallback(() => {
    reloadGrid.current();
    onChanged();
  }, [onChanged]);
  const fa = useFolderAlbum({ detail: mode.kind === "album" && detail?.album_id === albumId ? detail : null, active: !converting, refreshToken, onMoved: afterFolders });
  const { setFolder } = fa;
  useEffect(() => {
    if (fa.albumId === null) return;
    setTreeOpen((s) => (s.has(fa.albumId!) ? s : new Set(s).add(fa.albumId!)));
    if (pendingFolder.current !== null) {
      setFolder(pendingFolder.current);
      pendingFolder.current = null;
    } else setFolder("");
  }, [fa.albumId, setFolder]);
  const listView = fa.isTree && fa.view === "list";
  const shownFilter = useMemo(
    () => (fa.isTree && fa.albumId !== null && gridFilter !== NOTHING ? albumFolderFilter(gridFilter, fa.albumId, fa.folder, listView) : gridFilter),
    [fa.isTree, fa.albumId, fa.folder, listView, gridFilter],
  );
  const groupBy = useMemo<GroupLevel[]>(() => (listView ? ["folder"] : []), [listView]);
  // The cover wall and a new hand-picked album show no photos: nothing to ask the engine.
  const data = useGridData(mode.kind === "wall" ? NOTHING : shownFilter, groupBy, false, sort.sort as SortKey[], mode.kind === "wall" || gridFilter === NOTHING);
  reloadGrid.current = () => data.reload();
  // The List view's headings: Expand all / Collapse all, and the album's own "When opened" choice.
  const folds = useGroupFolds(data.groups, `album.${albumId ?? "new"}`, [albumId, entered, listView]);
  // Photos removed from the album (or deleted) leave the selection when the grid loads again.
  useSelectionPrune(shownFilter, data.loading, selection, setSelection, 0, mode.kind === "wall" || gridFilter === NOTHING);
  // Set as album cover (CC-062) loads the covers again.
  const [coverVersion, setCoverVersion] = useState(0);
  const covers = useCovers(albums, coverVersion);

  const changedAll = useCallback(() => {
    void reload();
    onChanged();
  }, [reload, onChanged]);

  /** An album's change was taken back: the album, its rules and its photos as they are again, when it is still open. */
  const shownAgain = useCallback((id: number) => {
    changedAll();
    setCoverVersion((v) => v + 1);
    const k = latestAlbum.current;
    if (k.albumId !== id) return;
    setConverting(false);
    setSortKey(null);
    void k.loadDetail(id).then((d) => {
      if (!d) return;
      setDraft(d.rules);
      k.data.reload();
    });
  }, [changedAll]);
  /** The album was made a moment ago and Undo took it away again: back to every album. */
  const madeUndone = useCallback((id: number) => {
    if (latestAlbum.current.albumId === id) setMode({ kind: "wall" });
    changedAll();
  }, [changedAll]);

  // After any change to photos (from here or another window) the photos, the count and the list load again.
  const seenToken = useRef(refreshToken);
  const latestAlbum = useRef({ albumId, data, loadDetail, reload });
  latestAlbum.current = { albumId, data, loadDetail, reload };
  useEffect(() => {
    if (seenToken.current === refreshToken) return;
    seenToken.current = refreshToken;
    const k = latestAlbum.current;
    void k.reload();
    if (k.albumId === null) return;
    k.data.reload();
    void k.loadDetail(k.albumId);
  }, [refreshToken]);

  // Photo Review's photo screens act on the album's chosen photos while its photos are shown.
  const showingPhotos = mode.kind !== "wall";
  useEffect(() => onSelection?.(showingPhotos ? selection : null), [onSelection, showingPhotos, selection]);
  useEffect(() => () => onSelection?.(null), [onSelection]);
  // The right panel shows the album; a photo's details only when asked for, and the album again once none is chosen.
  const anyChosen = selection.ids.size > 0;
  useEffect(() => {
    if (!anyChosen) setShowDetails(false);
  }, [anyChosen]);
  const openDetails = useCallback(() => {
    if (!anyChosen) return notify("Choose a photo first: click one in the album, then choose Details.");
    setShowDetails(true);
  }, [anyChosen, notify]);
  // --- going between the wall and an album -------------------------------------------------
  const toWall = useCallback(() => {
    if (changed) return notify(`The rules of ${detail?.name} are changed but not saved: Save rules or Cancel first.`);
    setMode({ kind: "wall" });
    setFilterWindow(false);
  }, [changed, detail, notify]);
  const open = (id: number) => {
    if (changed) return notify(`The rules of ${detail?.name} are changed but not saved: Save rules or Cancel first.`);
    if (id === albumId) setFolder("");
    setEntered((n) => n + 1); // the groups start as the album's "When opened" says, whatever was folded before
    setMode({ kind: "album", id });
  };
  /** A folder clicked in an album's tree: that album, at that folder. */
  const openFolder = (id: number, f: string) => {
    if (id === albumId) return setFolder(f);
    if (changed) return notify(`The rules of ${detail?.name} are changed but not saved: Save rules or Cancel first.`);
    pendingFolder.current = f;
    setMode({ kind: "album", id });
  };
  const startNew = (isSmart: boolean) => {
    if (changed) return notify(`The rules of ${detail?.name} are changed but not saved: Save rules or Cancel first.`);
    setMode({ kind: "new", smart: isSmart });
  };

  // --- the photos' controls: those of the Photos grid (usePhotoGridControls), plus Remove from album --------
  const ownMarks = useMarks(() => data.reload());
  const elsewhere = (what: string) => () => notify(`${what} opens from the Photos tab: open the album there.`);
  /** Back from the large view or the editor: the photo last shown is focused (and chosen, unless several
   * were), and the album's grid keeps it in view. */
  const backToPhoto = useCallback(
    (last: number) => setSelection((s) => (s.ids.size > 1 ? { ...s, focus: last } : { ids: new Set([last]), anchor: last, focus: last })),
    [],
  );
  const askDates = useCallback(() => {
    setShowDetails(true);
    datesAsk.ask();
  }, [datesAsk]);
  const askTitle = useCallback(() => {
    setShowDetails(true);
    titleAsk.ask();
  }, [titleAsk]);
  const acts: PhotoActions = actions
    ? { ...actions, openEdit: (_back, tool) => actions.openEdit(backToPhoto, tool), openUnderwater: () => actions.openUnderwater(backToPhoto), askDates, askTitle }
    : {
      marks: ownMarks,
      showMarks: true,
      addToAlbum: elsewhere("Add to album"),
      openEdit: elsewhere("Edit"),
      openUnderwater: elsewhere("Underwater fix"),
      compare: elsewhere("Compare"),
      deleteMarked: elsewhere("Delete marked photos"),
      setOwner: elsewhere("Set owner"),
      exportPhotos: elsewhere("Export"),
      rotate: elsewhere("Rotate"),
      notBuilt: (what) => notify(`${what} is not built in the screens yet.`),
      refresh: () => data.reload(),
      askDates,
      askTitle,
    };
  /** A hand-picked album you can take photos out of (a smart album's rules decide what it holds). */
  const handPicked = mode.kind === "album" && !!detail && detail.membership === "hand_picked" && !converting;
  const removeFromAlbum = async (ids: number[]) => {
    setAsking(null);
    if (!detail || !handPicked) return;
    const album = detail;
    const ok = await takeOutOfAlbum(album, ids, notify, fail, () => {
      data.reload();
      void loadDetail(album.album_id);
      changedAll();
    });
    if (ok) setSelection(EMPTY_SELECTION);
  };
  const removeFromTree = async (ids: number[]) => {
    if (!detail || !fa.isTree) return;
    const album = detail;
    const ok = await takeOutOfAlbum(album, ids, notify, fail, () => {
      afterFolders();
      void loadDetail(album.album_id);
    });
    if (ok) setSelection(EMPTY_SELECTION);
  };
  /** Set as album cover (CC-062): the one chosen photo becomes the cover the wall and the list show. */
  const setCover = async (ids: number[]) => {
    if (!detail) return;
    const album = detail;
    if (ids.length !== 1)
      return notify(ids.length ? `Choose just one photo to be the cover of ${album.name}.` : `Click the photo you want on the cover of ${album.name}, then choose Set as album cover.`);
    await coverTo(album.album_id, ids[0], `This photo is now the cover of ${album.name}.`, "Set as album cover");
  };
  /** The cover chosen, or with null the album's first photo; Undo brings back the cover shown before. */
  const coverTo = async (album_id: number, photo_id: number | null, said: string, what: string) => {
    const put = (p: number | null) => call("albums/set_album_cover", { album_id, photo_id: p }).then(() => setCoverVersion((v) => v + 1));
    try {
      const before = await call("albums/get_album_cover", { album_id });
      await put(photo_id);
      notify(said, "done", { label: "Undo", run: () => put(before?.photo_id ?? null) });
    } catch (e) {
      fail(e, what);
    }
  };
  const firstPhotoCover = (id: number, name: string) => coverTo(id, null, `${name} shows its first photo as its cover again.`, "Use the first photo as cover");
  const inAlbum = mode.kind === "album" && !!detail && !converting;
  const extras: GridExtra[] = [
    { label: "Details", run: openDetails },
    ...(inAlbum ? [{ label: "Set as album cover", run: () => void setCover(targetIds(selection)), icon: <ImageUp size={14} aria-hidden="true" /> }] : []),
    ...(fa.isTree ? [{ label: "Move to album folder…", run: () => fa.askMove(targetIds(selection)), icon: <FolderInput size={14} aria-hidden="true" /> }] : []),
    ...(handPicked ? [{ label: "Remove from album", run: () => void removeFromAlbum(targetIds(selection)), icon: <SquareMinus size={14} aria-hidden="true" /> }] : []),
    ...(fa.isTree ? [{ label: "Remove from album", run: () => void removeFromTree(targetIds(selection)), icon: <SquareMinus size={14} aria-hidden="true" /> }] : []),
  ];
  const order = data.order;
  const grid = usePhotoGridControls({
    actions: acts,
    selection,
    setSelection,
    order,
    openLargeIds: (ids, startId) => onOpenLarge(ids, startId, backToPhoto),
    filter: shownFilter, // the photos shown: in Folders view this folder's own, not the whole album's
    sort: sort.sort as SortKey[],
    sizeKey: "pyphoto.albumGridSize",
    defaultSize: "small",
    extras,
    // In a hand-picked album Delete asks to take the photos out of the album, not to delete them.
    onDelete: handPicked
      ? (ids) => (ids.length ? setAsking(ids) : notify("Choose photos first, then Delete asks to take them out of this album."))
      : undefined,
    onEscape: toWall,
  });

  // The album's photos have the Photos grid's keys; Esc with nothing chosen goes back to the cover wall.
  // Keys typed here stay out of the Photos grid behind, and out of the album's text fields.
  // Esc with the photo details shown goes back to the album first.
  const keys = useRef({ toWall, mode, grid, showDetails, openDetails });
  keys.current = { toWall, mode, grid, showDetails, openDetails };
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (isTyping(e.target) || keepsOwnKeys(e) || windowOver(null)) return;
      const k = keys.current;
      const plain = !e.ctrlKey && !e.metaKey && !e.altKey;
      if (k.mode.kind !== "wall" && plain && e.key === "Escape" && k.showDetails) {
        e.preventDefault();
        e.stopPropagation();
        setShowDetails(false);
        return;
      }
      if (k.mode.kind !== "wall" && k.grid.handleKey(e)) {
        e.stopPropagation();
        return;
      }
      if (e.key === "Escape") e.preventDefault();
      else if (e.ctrlKey || e.metaKey || e.key.startsWith("F")) return;
      e.stopPropagation();
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, []);

  // --- moving albums and photos by dragging -------------------------------------------------
  const byId = useMemo(() => new Map((albums ?? []).map((a) => [a.album_id, a])), [albums]);
  const moveInto = async (id: number, parent: number | null) => {
    const a = byId.get(id);
    if (!a || a.parent_id === parent) return;
    if (parent === id) return;
    try {
      await call("albums/set_album_parent", { album_id: id, parent_id: parent });
      const where = parent === null ? "the top level" : byId.get(parent)?.name ?? "the album";
      notify(`Moved ${a.name} into ${where}.`, "done", {
        label: "Undo",
        run: () => undoTreeChange(id)().then(() => shownAgain(id)),
      });
      changedAll();
      if (albumId === id) void loadDetail(id);
    } catch (e) {
      fail(e, `Moving ${a.name}`);
    }
  };
  /** Photos dropped on an album (or on a folder of a folder-tree album): put in, whatever kind it is (CC-069). */
  const addPhotos = async (id: number, ids: number[], folder: string | null = null) => {
    try {
      const target = await findTarget(id);
      if (!target) return;
      await putInAlbum(target, target.add_by === "folder" ? (folder ?? "") : null, ids, notify, fail, () => {
        changedAll();
        if (albumId === id) {
          data.reload();
          void loadDetail(id);
        }
      });
    } catch (e) {
      fail(e, "Add to album");
    }
  };
  const dropProps = (key: string, target: number | null) => ({
    onDragOver: (e: DragEvent) => {
      if (![...e.dataTransfer.types].some((t) => t === DRAG_ALBUM || t === DRAG_PHOTOS)) return;
      e.preventDefault();
      setDropOn(key);
    },
    onDragLeave: () => setDropOn((d) => (d === key ? null : d)),
    onDrop: (e: DragEvent) => {
      e.preventDefault();
      setDropOn(null);
      const album = e.dataTransfer.getData(DRAG_ALBUM);
      const photos = e.dataTransfer.getData(DRAG_PHOTOS);
      if (album) void moveInto(Number(album), target);
      else if (photos) {
        if (target === null) return notify("Drop photos on an album, or on one of its folders, to put them in it.");
        void addPhotos(target, JSON.parse(photos) as number[]);
      }
    },
  });
  const dragAlbum = (id: number) => ({
    draggable: true,
    onDragStart: (e: DragEvent) => {
      e.dataTransfer.setData(DRAG_ALBUM, String(id));
      e.dataTransfer.effectAllowed = "move";
    },
  });

  // --- saving -------------------------------------------------------------------------------
  const saveRules = async () => {
    if (!detail) return;
    try {
      const d = await call("albums/update_album", { album_id: detail.album_id, changes: { rules: draft ?? makeFilter() } });
      setDetail(d);
      setDraft(d.rules);
      notify(`Saved the rules of ${d.name}: it holds ${photoWords(d.photo_count)} now.`, "done", {
        label: "Undo",
        run: () => call("albums/update_album", { album_id: d.album_id, changes: { rules: detail.rules ?? makeFilter() } }).then(() => shownAgain(d.album_id)),
      });
      changedAll();
    } catch (e) {
      fail(e, "Save rules");
    }
  };
  const saveSort = async (a: AlbumDetail, by: SortKey[], words: string) => {
    try {
      await call("albums/update_album", { album_id: a.album_id, changes: { sort: by } });
      notify(`${a.name} is sorted: ${words}.`, "done", {
        label: "Undo",
        run: () => call("albums/update_album", { album_id: a.album_id, changes: { sort: a.sort } }).then(() => shownAgain(a.album_id)),
      });
      void loadDetail(a.album_id);
    } catch (e) {
      fail(e, "Sort");
    }
  };
  const cancelRules = () => {
    if (converting) setConverting(false);
    setDraft(detail?.rules ?? null);
  };
  const makeSmart = async () => {
    if (!detail) return;
    if (!hasRules(draft)) return notify("Pick what it holds first: click a word in the row above, such as Date or Rating.");
    try {
      const d = await call("albums/set_album_membership", { album_id: detail.album_id, membership: "filter", rules: draft! });
      setConverting(false);
      setDetail(d);
      setDraft(d.rules);
      notify(`${d.name} is a smart album now: it holds ${photoWords(d.photo_count)} and fills itself.`, "done", { label: "Undo", run: () => undoTreeChange(d.album_id)().then(() => shownAgain(d.album_id)) });
      changedAll();
    } catch (e) {
      fail(e, "Change to smart album");
    }
  };
  const create = async () => {
    if (!isNew) return;
    const problem = nameProblem(form.name);
    if (problem) {
      nameRef.current?.focus();
      return notify(problem.replace("the album", mode.smart ? "the smart album" : "the album") + " The name goes at the top right.", "warn");
    }
    try {
      let a = await call("albums/create_album", {
        album: {
          name: form.name.trim(),
          parent_id: form.parent,
          membership: mode.smart ? "filter" : "hand_picked",
          ...(mode.smart ? { rules: draft ?? makeFilter(), group_by: form.groupBy as GroupLevel[] } : {}),
          is_protected: form.protect,
          is_pinned: form.pin,
        },
      });
      if (form.people.length) a = await call("albums/set_album_shared_with", { album_id: a.album_id, person_ids: form.people });
      notify(mode.smart ? `Made the smart album ${a.name} with ${photoWords(a.photo_count)}.` : `Made the album ${a.name}. Add photos from Photos with Add to album, or drag them here.`, "done", {
        label: "Undo",
        run: () => undoTreeChange(a.album_id)().then(() => madeUndone(a.album_id)),
      });
      changedAll();
      setMode({ kind: "album", id: a.album_id });
    } catch (e) {
      fail(e, mode.smart ? "Create smart album" : "Create album");
    }
  };

  // --- photos in the middle -----------------------------------------------------------------
  const photoDrag = photoDragProps(selection, pressed);
  /** List view: a heading's tick box chooses every photo under it. */
  const selectGroup = async (g: GridGroup, on: boolean) => {
    try {
      const found = await groupPhotoIds(shownFilter, groupBy, g.keys);
      setSelection((s) => {
        const ids = new Set(s.ids);
        for (const id of found) {
          if (on) ids.add(id);
          else ids.delete(id);
        }
        return { ...s, ids, every: false };
      });
    } catch (e) {
      fail(e, "Choose the folder's photos");
    }
  };

  if (albums === null) return <div className="al-window al-tab" aria-busy="true" />;

  if (mode.kind === "wall") {
    if (!albums.length) return <EmptyAlbums onNew={() => startNew(false)} onNewSmart={() => startNew(true)} />;
    return (
      <CoverWall
        albums={albums}
        covers={covers}
        onOpen={open}
        onChooseCover={(id) => {
          open(id);
          notify("Right-click the photo you want on the cover, then choose Set as album cover.");
        }}
        onFirstPhotoCover={(id) => void firstPhotoCover(id, albums.find((a) => a.album_id === id)?.name ?? "The album")}
        onNew={() => startNew(false)}
        onNewSmart={() => startNew(true)}
        dropProps={dropProps}
        dragAlbum={dragAlbum}
        dropOn={dropOn}
        tools={tools}
      />
    );
  }

  // --- the album view -----------------------------------------------------------------------
  const title = isNew ? form.name.trim() || (mode.smart ? "Untitled smart album" : "Untitled album") : detail?.name ?? "";
  const parentName = (id: number | null | undefined) => (id === null || id === undefined ? null : byId.get(id)?.name ?? null);
  const inside = parentName(isNew ? form.parent : detail?.parent_id);
  const total = data.total;
  const was = detail?.photo_count ?? 0;
  /** In a folder of a folder-tree album the head counts that folder's photos. */
  const treeHere = fa.isTree && fa.folder ? fa.folders?.find((x) => x.folder === fa.folder) : undefined;

  const headWords = isNew
    ? smart
      ? `new smart album · ${total === null ? "…" : photoWords(total)}`
      : "new album · no photos yet"
    : changed
      ? total === null
        ? "…"
        : `${photoWords(total)} would match, was ${was.toLocaleString()}`
      : `${treeHere ? photoWords(treeHere.total_count) : total === null || fa.isTree ? photoWords(was) : photoWords(total)}${inside ? ` · inside ${inside}` : ""}`;

  let strip: ReactNode = null;
  if (isNew && smart) {
    strip = (
      <div className="al-strip">
        {hasRules(draft) ? (
          <span>
            <strong>{total === null ? "…" : `${photoWords(total)} match.`}</strong> New ones that match join by themselves.
          </span>
        ) : (
          <span>
            <strong>{total === null ? "…" : `${photoWords(total)}: every photo.`}</strong> Click a word in the row above, such as Date or Rating, to narrow it.
            {photosFilter && hasRules(photosFilter) && (
              <button className="link al-from-photos" onClick={() => setDraft(photosFilter)}>
                Start from the search in Photos
              </button>
            )}
          </span>
        )}
        <span className="spacer" />
        <button className="btn primary" onClick={() => void create()}>
          <Check size={13} aria-hidden="true" /> Create smart album
        </button>
        <button className="btn ghost" onClick={toWall}>
          Cancel
        </button>
      </div>
    );
  } else if (isNew) {
    strip = (
      <div className="al-strip">
        <span>
          <strong>Name it on the right,</strong> then add photos from Photos with Add to album, or drag them here.
        </span>
        <span className="spacer" />
        <button className="btn primary" onClick={() => void create()}>
          <Check size={13} aria-hidden="true" /> Create album
        </button>
        <button className="btn ghost" onClick={toWall}>
          Cancel
        </button>
      </div>
    );
  } else if (converting) {
    strip = (
      <div className="al-strip">
        <span>
          <strong>Pick what it holds.</strong> When you save, its {photoWords(detail?.photo_count ?? 0)} put in by hand are let go and it fills itself.
        </span>
        <span className="spacer" />
        <button className="btn primary" onClick={() => void makeSmart()}>
          <Check size={13} aria-hidden="true" /> Make it a smart album
        </button>
        <button className="btn ghost" onClick={cancelRules}>
          Cancel
        </button>
      </div>
    );
  } else if (changed) {
    const diff = (total ?? was) - was;
    strip = (
      <div className="al-strip">
        <span>
          <strong>
            {total === null ? "…" : `${total.toLocaleString()} will match, ${diff === 0 ? "the same as now" : `${Math.abs(diff).toLocaleString()} ${diff > 0 ? "more" : "fewer"} than now`}.`}
          </strong>{" "}
          Nothing changes until you save.
        </span>
        <span className="spacer" />
        <button className="btn primary" onClick={() => void saveRules()}>
          <Check size={13} aria-hidden="true" /> Save rules
        </button>
        <button className="btn ghost" onClick={cancelRules}>
          Cancel
        </button>
      </div>
    );
  } else if (smart && !converting && !hasRules(draft)) {
    // A smart album with no rules holds every photo (D-47): say so quietly, near its rules.
    strip = (
      <p className="al-norules muted" role="note">
        No rules yet: this album holds all {total === null ? "…" : total.toLocaleString()} photos. Add a rule above to narrow it.
      </p>
    );
  }

  const listRow = (a: AlbumNode, key: string, depth: number) => {
    const on = !isNew && a.album_id === albumId;
    const tree = isTreeAlbum(a) && key.startsWith("a");
    const treeShown = treeOpen.has(a.album_id);
    return (
      <li key={key} className={tree ? "al-li-tree" : undefined}>
        {tree && (
          <button
            className="al-tree-arrow"
            style={{ left: 2 + depth * 18 }}
            aria-expanded={treeShown}
            aria-label={`${treeShown ? "Close" : "Open"} the folders of ${a.name}`}
            onClick={() => setTreeOpen((s) => {
              const n = new Set(s);
              if (n.has(a.album_id)) n.delete(a.album_id);
              else n.add(a.album_id);
              return n;
            })}
          >
            {treeShown ? <ChevronDown size={18} aria-hidden="true" /> : <ChevronRight size={18} aria-hidden="true" />}
          </button>
        )}
        <button
          className={`al-li${on ? " on" : ""}${dropOn === key ? " drop" : ""}`}
          style={{ paddingLeft: (tree ? 28 : 8) + depth * 18 }}
          aria-current={on}
          onClick={() => open(a.album_id)}
          {...dragAlbum(a.album_id)}
          {...dropProps(key, a.album_id)}
        >
          <AlbumThumb photo={covers.get(a.album_id)} smart={a.membership === "filter"} />
          <span className="al-li-text">
            <span className="al-li-name">{a.name}</span>
            <span className={`al-li-kind${a.membership === "filter" ? " smart" : ""}`}>
              {a.membership === "filter" && <FilterIcon size={10} aria-hidden="true" />} {KIND_WORDS[a.membership]}
            </span>
          </span>
          <span className="al-li-marks">
            {a.is_pinned && key.startsWith("p") && <Pin size={11} aria-label="Pinned" />}
            {a.export_enabled && <Upload size={11} aria-label="Exported" />}
            {a.is_protected && <Lock size={11} aria-label="Protected" />}
          </span>
          <span className="al-li-count">{a.photo_count_with_sub_albums.toLocaleString()}</span>
        </button>
        {isTreeAlbum(a) && key.startsWith("a") && treeOpen.has(a.album_id) && (
          <AlbumTreeRows
            album={a}
            current={on && fa.isTree ? fa : null}
            indent={14 + depth * 18}
            refreshToken={refreshToken}
            onChoose={(f) => openFolder(a.album_id, f)}
            onDropPhotos={(f, ids) => (on && fa.isTree ? void fa.move(ids, f) : void addPhotos(a.album_id, ids, f))}
            onMenu={(f, x, y) => (on && fa.isTree ? fa.openMenu(f, x, y) : openFolder(a.album_id, f))}
          />
        )}
      </li>
    );
  };
  const pinned = albums.filter((a) => a.is_pinned);

  return (
    <div className="al-window al-tab al-view" role="region" aria-label="Albums">
      <aside className="al-left">
        <div className="al-left-tools">
          <button className="btn ghost al-back" onClick={toWall} title="All albums (Esc)">
            <ArrowLeft size={14} aria-hidden="true" /> All albums
          </button>
          <button className="btn" onClick={() => startNew(false)}>
            <Plus size={14} aria-hidden="true" /> New album
          </button>
          <button className="btn" onClick={() => startNew(true)}>
            <FilterIcon size={13} aria-hidden="true" /> New smart album
          </button>
        </div>
        <div className="al-list">
          {pinned.length > 0 && (
            <>
              <div className="al-label">Pinned</div>
              <ul>{pinned.map((a) => listRow(a, `p${a.album_id}`, 0))}</ul>
            </>
          )}
          <div className={`al-label${dropOn === "top" ? " drop" : ""}`} {...dropProps("top", null)} title="Drop an album here to put it at the top level">
            All albums
          </div>
          <ul>
            {isNew && (
              <li>
                <div className="al-li on new" aria-current>
                  <span className="al-thumb dashed">{smart ? <FilterIcon size={13} aria-hidden="true" /> : <PanelTop size={13} aria-hidden="true" />}</span>
                  <span className="al-li-text">
                    <span className="al-li-name">{title}</span>
                    <span className={`al-li-kind${smart ? " smart" : ""}`}>
                      {smart && <FilterIcon size={10} aria-hidden="true" />} {smart ? "Smart" : "Hand-picked"}
                    </span>
                  </span>
                  <span className="al-li-count">{smart ? (total ?? 0).toLocaleString() : "0"}</span>
                </div>
              </li>
            )}
            {/* a pinned top-level album with nothing inside is listed once, under Pinned (as the mockup draws it) */}
            {albums.filter((a) => !(a.is_pinned && a.parent_id === null && !a.has_children)).map((a) => listRow(a, `a${a.album_id}`, a.path.length - 1))}
          </ul>
          {!albums.length && !isNew && <p className="muted al-pad">Your albums will be listed here.</p>}
        </div>
        <div className="al-left-foot muted">Drag an album onto another to put it inside.</div>
      </aside>

      <main className="al-middle" {...(!smart && albumId !== null ? dropProps("middle", albumId) : {})}>
        {smart ? (
          <FilterBar filter={hasRules(draft) ? draft : null} onChange={setDraft} onOpenWindow={() => setFilterWindow(true)} noRules="No rules yet" />
        ) : (
          <div className="al-hand-line">
            <PanelTop size={13} aria-hidden="true" /> <strong>Hand-picked</strong>
            <span className="muted"> · add photos from Photos with Add to album, or drag them here</span>
          </div>
        )}
        {strip}
        <div className="al-head">
          <strong>{fa.isTree && fa.folder && detail ? [detail.name, ...fa.folder.split("/")].join(" › ") : title}</strong> <span className="muted">{headWords}</span>
          {smart && hasRules(draft) && <InReviewNote filter={gridFilter} onShow={() => setWithReview(draft)} also="A smart album leaves them out." />}
          <span className="spacer" />
          {!isNew && detail && (
            <button className="btn ghost small" onClick={() => {
                onOpenInPhotos(detail, smart ? (hasRules(draft) ? draft : ALL_PHOTOS) : albumPhotosFilter(detail, null));
              }} title="Show these photos in the Photos grid">
              <ImagePlus size={13} aria-hidden="true" /> Open in Photos
            </button>
          )}
          {grid.sizeButtons}
          <div className="shortcut-wrap">
            <button className="btn ghost small al-sort" aria-expanded={sortOpen} onClick={() => setSortOpen(!sortOpen)}>
              <span className="muted">Sort</span> {sort.words}
            </button>
            {sortOpen && (
              <Popover onClose={() => setSortOpen(false)} className="right" label="Sort">
                <ul className="menu-list-inline">
                  {SORTS.map((s) => (
                    <li key={s.key}>
                      <button
                        className="menu-item"
                        role="menuitemradio"
                        aria-checked={s.key === sort.key}
                        onClick={() => {
                          setSortOpen(false);
                          setSortKey(s.key);
                          if (detail && !isNew && s.key !== sort.key) void saveSort(detail, s.sort, s.words);
                        }}
                      >
                        <span className="menu-check">{s.key === sort.key ? <Check size={13} aria-hidden="true" /> : null}</span>
                        {s.words}
                      </button>
                    </li>
                  ))}
                </ul>
              </Popover>
            )}
          </div>
        </div>
        {fa.isTree && detail && (
          <div className="al-folderbar">
            <ViewSwitch view={fa.view} onView={fa.setView} />
            <FolderPath albumName={detail.name} folder={fa.folder} onGo={setFolder} onDropPhotos={(f, ids) => void fa.move(ids, f)} />
            {listView && <GroupFoldButtons folds={folds} withChoice />}
          </div>
        )}
        <div className="grid-area al-grid" {...photoDrag} {...grid.areaProps}>
          <PhotoGrid
            lead={
              // Folders view: this folder's folders first, then its own photos, in one scrolling area (a file manager)
              fa.isTree && detail && fa.view === "folders" && fa.folders ? (
                <FolderTiles
                  albumName={detail.name}
                  folders={fa.folders}
                  folder={fa.folder}
                  onGo={setFolder}
                  onDropPhotos={(f, ids) => void fa.move(ids, f)}
                  onMenu={fa.openMenu}
                  onNewFolder={fa.askNewFolder}
                />
              ) : undefined
            }
            data={data}
            draggablePhotos
            {...grid.gridProps}
            selection={selection}
            folded={listView ? folds.folded : NO_FOLDS}
            grouped={listView}
            onOpen={(id) => grid.openLarge(id)}
            onFold={folds.toggle}
            onSelectGroup={(g, on) => void selectGroup(g, on)}
            emptyState={
              fa.isTree && !changed && fa.view === "folders" ? (
                // the tiles above say what this folder holds
                <span className="al-empty-none" />
              ) : fa.isTree && !changed ? (
                <div className="al-empty">
                  <strong>{fa.view === "folders" ? "No photos directly in this folder" : "No photos in this folder yet"}</strong>
                  <p className="muted">Drag photos onto a folder in the list on the left, or right-click photos and choose Move to album folder…</p>
                </div>
              ) : (
                <AlbumEmpty smart={smart} isNew={isNew} rules={hasRules(draft)} />
              )
            }
          />
        </div>
        {grid.toolBar}
      </main>

      <div className="al-side">
      {showDetails && anyChosen ? (
        <>
        <div className="al-details-head">
          <h2>
            <Info size={18} aria-hidden="true" /> Photo details
          </h2>
          <button className="btn al-back-album" onClick={() => setShowDetails(false)} title="Back to album (Esc)">
            <ArrowLeft size={16} aria-hidden="true" /> Back to album
          </button>
        </div>
        <DetailsPanel
          ids={[...selection.ids]}
          focus={selection.focus}
          marks={acts.marks}
          onOpenLarge={(id) => grid.openLarge(id)}
          onNextIssue={() => void grid.nextIssue()}
          onChanged={acts.refresh}
          datesAsk={datesAsk}
          titleAsk={titleAsk}
        />
        </>
      ) : (
      <AlbumPanel
        albums={albums}
        detail={isNew ? null : detail}
        smart={smart}
        newForm={isNew ? form : null}
        onForm={setForm}
        nameRef={nameRef}
        onSaved={(d) => {
          setDetail(d);
          changedAll();
        }}
        onUndone={shownAgain}
        onDeleted={() => {
          setMode({ kind: "wall" });
          changedAll();
        }}
        onToHandPicked={(d) => {
          setDetail(d);
          setDraft(null);
          changedAll();
        }}
        onToSmart={() => {
          setConverting(true);
          setDraft(null);
        }}
      />
      )}
      </div>
      {grid.menu}
      {fa.overlays}
      {asking && detail && (
        <Modal
          title="Remove from album"
          onClose={() => setAsking(null)}
          foot={
            <>
              <button className="btn ghost" onClick={() => setAsking(null)}>
                Cancel
              </button>
              <button className="btn primary" autoFocus onClick={() => void removeFromAlbum(asking)}>
                Remove from album
              </button>
            </>
          }
        >
          <p>
            Take {photoWords(asking.length)} out of <strong>{detail.name}</strong>? {asking.length === 1 ? "It stays" : "They stay"} in your archive and in your other albums; nothing is deleted.
          </p>
          <p className="muted small">To delete photos, mark them with a red X (X), then choose Delete marked photos… (Ctrl+Delete).</p>
        </Modal>
      )}
      {filterWindow && (
        <FilterWindow
          initial={hasRules(draft) ? draft : null}
          base={null}
          canSave={false}
          showWords="Use these rules"
          onClose={() => setFilterWindow(false)}
          onShow={(f) => {
            setDraft(f);
            setFilterWindow(false);
          }}
        />
      )}
    </div>
  );
}

function AlbumEmpty({ smart, isNew, rules }: { smart: boolean; isNew: boolean; rules: boolean }) {
  if (smart && !rules) {
    // No rules holds every photo (D-47): empty only while the archive has none.
    return (
      <div className="al-empty">
        <strong>No photos in the archive yet</strong>
        <p className="muted">With no rules this album holds every photo. Import some and they show up here.</p>
      </div>
    );
  }
  if (smart) {
    return (
      <div className="al-empty">
        <strong>No photo matches these rules</strong>
        <p className="muted">Take a rule away with its ×, or change one, and the photos show up here as you go.</p>
      </div>
    );
  }
  return (
    <div className="al-empty">
      <span className="al-empty-icon">
        <PanelTop size={22} aria-hidden="true" />
      </span>
      <strong>{isNew ? "Name it, then add photos" : "No photos in this album yet"}</strong>
      <p className="muted">Select photos in Photos and choose Add to album, or drag them here from another album.</p>
    </div>
  );
}


/** A folder-tree album (CC-064): one smart album grouped by its folders. */
function isTreeAlbum(a: AlbumNode): boolean {
  return a.membership === "filter" && (a.group_by ?? []).includes("folder");
}

/** The folder rows under an album in the list: the open album's own folders, or loaded for another album. */
function AlbumTreeRows({ album, current, indent, refreshToken, onChoose, onDropPhotos, onMenu }: {
  album: AlbumNode;
  current: ReturnType<typeof useFolderAlbum> | null;
  indent: number;
  refreshToken: number;
  onChoose: (folder: string) => void;
  onDropPhotos: (folder: string, ids: number[]) => void;
  onMenu: (folder: string, x: number, y: number) => void;
}) {
  const loaded = useAlbumFolders(current ? null : album.album_id, refreshToken);
  const folders = current ? current.folders : loaded;
  if (!folders) return null;
  return (
    <FolderTreeRows
      folders={folders}
      albumName={album.name}
      indent={indent}
      chosen={current ? current.folder : null}
      onChoose={onChoose}
      onDropPhotos={onDropPhotos}
      onMenu={onMenu}
    />
  );
}
