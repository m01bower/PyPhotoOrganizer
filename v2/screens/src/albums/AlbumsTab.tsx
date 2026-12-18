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
 * Album changes save at once (no Write step); what reaches the photo files is still decided by
 * Settings › Features › Write into files, as everywhere else.
 */
import { ArrowLeft, Check, Filter as FilterIcon, ImagePlus, Lock, PanelTop, Pin, Plus, Upload } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState, type DragEvent, type MouseEvent, type ReactNode } from "react";
import { call } from "../api/client";
import { makeFilter } from "../api/filters";
import type { AlbumDetail, AlbumNode, Filter, GroupLevel, SortKey } from "../api/types";
import { FilterBar } from "../components/FilterBar";
import { FilterWindow } from "../components/FilterWindow";
import { PhotoGrid } from "../components/PhotoGrid";
import { Popover } from "../components/Popover";
import { useNotices } from "../state/notices";
import { EMPTY_SELECTION, clickSelect, selectMany, targetIds, type Selection } from "../state/selection";
import { useGridData } from "../state/useGridData";
import { useSelectionPrune } from "../state/useSelectionPrune";
import { AlbumPanel, type NewAlbumForm } from "./AlbumPanel";
import { CoverWall, EmptyAlbums } from "./CoverWall";
import { AlbumThumb, useCovers } from "./covers";
import { KIND_WORDS } from "./icons";
import { nameProblem } from "./NewAlbumDialog";
import { SORTS, albumPhotosFilter, allPhotosFilter, hasRules, loadAlbums, photoWords, sortChoice } from "./tree";
import "./albumsTab.css";
import { keepsOwnKeys, topWindowOpen } from "../state/keyScope";

export type AlbumsStart = { kind: "wall" } | { kind: "album"; id: number } | { kind: "new"; smart: boolean };

/** Drag data: an album being moved, or photos being put into an album. */
export const DRAG_ALBUM = "application/x-pyphoto-album";
export const DRAG_PHOTOS = "application/x-pyphoto-photos";

/** A filter that matches no photo: the cover wall, and a new hand-picked album. */
const NOTHING: Filter = makeFilter([{ type: "rule", kind: "photo_ids", photo_ids: [] }]);

function isTyping(t: EventTarget | null): boolean {
  const el = t as HTMLElement | null;
  return !!el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.tagName === "SELECT" || el.isContentEditable);
}

const same = (a: Filter | null, b: Filter | null) => JSON.stringify(a?.root.items ?? []) === JSON.stringify(b?.root.items ?? []);
/** A smart album with no rules holds every photo (D-47): its grid is All photos. */
const ALL_PHOTOS: Filter = allPhotosFilter();

export function AlbumsTab({ start = { kind: "wall" }, onChanged, onOpenLarge, onOpenInPhotos, photosFilter = null, tools }: {
  start?: AlbumsStart;
  /** Albums changed: the sidebar and grid show it. */
  onChanged: () => void;
  onOpenLarge: (ids: number[], start: number) => void;
  /** Open in Photos: the album's photos in the Photos grid (a smart album's rules go into its filter bar). */
  onOpenInPhotos: (album: AlbumDetail, filter: Filter) => void;
  /** The search in Photos, offered as a start for a new smart album. */
  photosFilter?: Filter | null;
  /** Buttons Photo Review adds to the cover wall (Export to a photo frame…). */
  tools?: ReactNode;
}) {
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
    setSortKey(null);
    setForm({ name: "", parent: null, people: [], protect: false, pin: false, groupBy: [] });
    setTimeout(() => nameRef.current?.focus(), 0);
  }, [newKind]);

  const isNew = mode.kind === "new";
  const smart = isNew ? mode.smart : detail?.membership === "filter" || converting;
  const changed = !isNew && !converting && smart && !same(draft, detail?.rules ?? null);
  const sort = sortChoice(sortKey ? SORTS.find((s) => s.key === sortKey)?.sort : detail?.sort, smart);
  const gridFilter = useMemo<Filter>(() => {
    if (smart) return hasRules(draft) ? draft : ALL_PHOTOS;
    if (isNew || !detail) return NOTHING;
    return albumPhotosFilter(detail, null);
  }, [smart, draft, isNew, detail]);
  // The cover wall and a new hand-picked album show no photos: nothing to ask the engine.
  const data = useGridData(mode.kind === "wall" ? NOTHING : gridFilter, [], false, sort.sort as SortKey[], mode.kind === "wall" || gridFilter === NOTHING);
  // Photos removed from the album (or deleted) leave the selection when the grid loads again.
  useSelectionPrune(gridFilter, data.loading, selection, setSelection, 0, mode.kind === "wall" || gridFilter === NOTHING);
  const covers = useCovers(albums);

  const changedAll = useCallback(() => {
    void reload();
    onChanged();
  }, [reload, onChanged]);

  // --- going between the wall and an album -------------------------------------------------
  const toWall = useCallback(() => {
    if (changed) return notify(`The rules of ${detail?.name} are changed but not saved: Save rules or Cancel first.`);
    setMode({ kind: "wall" });
    setFilterWindow(false);
  }, [changed, detail, notify]);
  const open = (id: number) => {
    if (changed) return notify(`The rules of ${detail?.name} are changed but not saved: Save rules or Cancel first.`);
    setMode({ kind: "album", id });
  };
  const startNew = (isSmart: boolean) => {
    if (changed) return notify(`The rules of ${detail?.name} are changed but not saved: Save rules or Cancel first.`);
    setMode({ kind: "new", smart: isSmart });
  };

  // Esc goes back to the cover wall; keys typed here stay out of the Photos grid behind.
  const keys = useRef({ toWall, mode, data, selection, smart });
  keys.current = { toWall, mode, data, selection, smart };
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (isTyping(e.target) || keepsOwnKeys(e) || topWindowOpen() || document.querySelector(".popover, .modal-back, .large-view")) return;
      const k = keys.current;
      if (e.key === "Escape") {
        e.preventDefault();
        if (k.mode.kind !== "wall") k.toWall();
      } else if (e.key === " " && k.mode.kind !== "wall") {
        e.preventDefault();
        const ids = k.data.order();
        const startId = k.selection.focus ?? ids[0];
        if (startId !== undefined) onOpenLarge(ids, startId);
      } else if ((e.ctrlKey || e.metaKey) && (e.key === "a" || e.key === "A") && k.mode.kind !== "wall") {
        e.preventDefault();
        setSelection(selectMany(k.data.order()));
      } else if (e.ctrlKey || e.metaKey || e.key.startsWith("F")) {
        return;
      }
      e.stopPropagation();
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [onOpenLarge]);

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
        run: () => void call("albums/undo_album_change", {}).then(changedAll, (e) => fail(e, "Undo")),
      });
      changedAll();
      if (albumId === id) void loadDetail(id);
    } catch (e) {
      fail(e, `Moving ${a.name}`);
    }
  };
  const addPhotos = async (id: number, ids: number[]) => {
    const a = byId.get(id);
    if (!a) return;
    if (a.membership === "filter") return notify(`${a.name} is a smart album: its rules decide what it holds, so photos can't be dropped in. Drop them on a hand-picked album.`);
    try {
      const r = await call("albums/add_to_album", { album_id: id, photo_ids: ids });
      notify(r.changed ? `${photoWords(r.changed)} added to ${a.name}.` : `They are in ${a.name} already.`, "done");
      changedAll();
      if (albumId === id) data.reload();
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
        if (target === null) return notify("Drop photos on a hand-picked album to put them in it.");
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
      notify(`Saved the rules of ${d.name}: it holds ${photoWords(d.photo_count)} now.`, "done");
      changedAll();
    } catch (e) {
      fail(e, "Save rules");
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
      notify(`${d.name} is a smart album now: it holds ${photoWords(d.photo_count)} and fills itself.`, "done");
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
      notify(mode.smart ? `Made the smart album ${a.name} with ${photoWords(a.photo_count)}.` : `Made the album ${a.name}. Add photos from Photos with Add to album, or drag them here.`, "done");
      changedAll();
      setMode({ kind: "album", id: a.album_id });
    } catch (e) {
      fail(e, mode.smart ? "Create smart album" : "Create album");
    }
  };

  // --- photos in the middle -----------------------------------------------------------------
  const order = data.order;
  const onPhotoClick = useCallback((id: number, e: MouseEvent) => setSelection((s) => clickSelect(s, id, order(), { shift: e.shiftKey, ctrl: e.ctrlKey || e.metaKey })), [order]);
  const photoDrag = {
    draggable: true,
    onMouseDown: (e: MouseEvent) => {
      const cell = (e.target as HTMLElement).closest("[data-photo-id]");
      pressed.current = cell ? Number(cell.getAttribute("data-photo-id")) : null;
    },
    onDragStart: (e: DragEvent) => {
      const id = pressed.current;
      if (id === null) return e.preventDefault();
      const ids = selection.ids.has(id) ? targetIds(selection) : [id];
      e.dataTransfer.setData(DRAG_PHOTOS, JSON.stringify(ids));
      e.dataTransfer.effectAllowed = "copy";
    },
  };

  if (albums === null) return <div className="al-window al-tab" aria-busy="true" />;

  if (mode.kind === "wall") {
    if (!albums.length) return <EmptyAlbums onNew={() => startNew(false)} onNewSmart={() => startNew(true)} />;
    return (
      <CoverWall
        albums={albums}
        covers={covers}
        onOpen={open}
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

  const headWords = isNew
    ? smart
      ? `new smart album · ${total === null ? "…" : photoWords(total)}`
      : "new album · no photos yet"
    : changed
      ? total === null
        ? "…"
        : `${photoWords(total)} would match, was ${was.toLocaleString()}`
      : `${total === null ? photoWords(was) : photoWords(total)}${inside ? ` · inside ${inside}` : ""}`;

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
    return (
      <li key={key}>
        <button
          className={`al-li${on ? " on" : ""}${dropOn === key ? " drop" : ""}`}
          style={{ paddingLeft: 8 + depth * 18 }}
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
          <strong>{title}</strong> <span className="muted">{headWords}</span>
          <span className="spacer" />
          {!isNew && detail && (
            <button className="btn ghost small" onClick={() => {
                onOpenInPhotos(detail, smart ? (hasRules(draft) ? draft : ALL_PHOTOS) : albumPhotosFilter(detail, null));
              }} title="Show these photos in the Photos grid">
              <ImagePlus size={13} aria-hidden="true" /> Open in Photos
            </button>
          )}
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
                          if (detail && !isNew) void call("albums/update_album", { album_id: detail.album_id, changes: { sort: s.sort } }).catch((e) => fail(e, "Sort"));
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
        <div className="grid-area al-grid" {...photoDrag}>
          <PhotoGrid
            data={data}
            size="small"
            selection={selection}
            folded={new Set()}
            grouped={false}
            onPhotoClick={onPhotoClick}
            onOpen={(id) => onOpenLarge(order(), id)}
            onFold={() => undefined}
            onSelectGroup={() => undefined}
            emptyState={<AlbumEmpty smart={smart} isNew={isNew} rules={hasRules(draft)} />}
          />
        </div>
      </main>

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

