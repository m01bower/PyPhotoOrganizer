/**
 * The sidebar (Spec 7, Sidebar): boxed, folding sections in two groups by how they are used (the
 * operator's order, which overrides the boards'), with a thin line between them:
 * - finding and viewing photos: the All photos line (every photo, chosen when nothing narrower is),
 *   Pinned, Folders, Albums, Map, Tags;
 * - work: Review (Just imported with the recent imports, Needs review with its date levels,
 *   Duplicates, Similar photos, Location review, Trash), Ratings, Original folders. Saved filters
 *   are smart albums now (D-44), under Albums.
 * Each node shows its photo count; Pinned, Albums and Review start open. Clicking a node
 * shows its photos; Ctrl+click opens it in a new tab. A Review line opens its screen (the sidebar is
 * the Review screens' only home; there are no menus). Features switched off in Settings › Features hide their sections and lines.
 */
import {
  Calendar, CalendarX2, Check, ChevronDown, ChevronRight, ClipboardCheck, Copy, Download, Filter, Folder, Images, Info, Lock,
  MapPin, MapPinOff, Palette, Plus, Square, Star, Tag, Trash2, Upload, Waves, X,
} from "lucide-react";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type MouseEvent, type ReactNode } from "react";
import { call } from "../api/client";
import { ALBUM_NAMES } from "../api/filters";
import type { AlbumFolder, Feature, FilterRule, TreeName } from "../api/types";
import { useFeatures } from "../settings/holidaysFeature";
import { useNotices } from "../state/notices";
import { findTarget, putInAlbum } from "../albums/putIn";
import { Section, readFolds, saveFold } from "./Section";

const ICON = 14;

export type Pick =
  | { kind: "node"; ref: string; label: string }
  /** inReview: photos still waiting in review are shown too, as the line's count counts them (an album, a
   * folder of an album: CC-021, CC-069). */
  | { kind: "rule"; rule: FilterRule; label: string; inReview?: boolean };

interface Item {
  id: string;
  label: string;
  count?: number;
  hasChildren: boolean;
  pick?: Pick;
  extra?: ReactNode;
  /** Shown before the label: a line icon or a numbered level badge. */
  icon?: ReactNode;
  /** What the count is made of, said under the line. */
  note?: string;
  /** A thin line above this item (Needs review: the date levels, then the other lists). */
  divider?: boolean;
  /** A plain action instead of a pick (Albums: New album). */
  run?: () => void;
  /** The action opens a screen (the Review lines): drawn as an ordinary line, not as an action. */
  opens?: boolean;
  /** Listed but left out of the section heading's count. */
  uncounted?: boolean;
  /** A folding line open at the start (Review › Needs review), remembered under foldId. */
  startOpen?: boolean;
  foldId?: string;
  /** Shown as chosen when this is the active key (a run line whose screen shows a sidebar list). */
  activeKey?: string;
  /** Clicking the line also opens it (a folder-tree album opens its folders, CC-067). */
  openOnPick?: boolean;
  /** Photos dropped here go into this album, or this folder of a folder-tree album, by the put-in rules
   * (CC-067, CC-069; CC-073: every album line, as in the Albums tab). folder null: the album itself. */
  dropTo?: { albumId: number; folder: string | null; words: string };
}

/** What dropping photos on a folder line does (the Sidebar's own handler). */
const DropContext = createContext<((to: NonNullable<Item["dropTo"]>, ids: number[]) => void) | null>(null);
const DRAG_PHOTOS = "application/x-pyphoto-photos";

type Loader = (parent: string | null) => Promise<Item[]>;

interface Props {
  activeKey: string | null;
  onPick: (p: Pick, newTab: boolean) => void;
  /** Changes when marks or dates change, so counts are fetched again. */
  refreshToken: number;
  /** Photos were moved to another folder of an album here (CC-067): the grid loads again. */
  onChanged?: () => void;
}

function pickKey(p: Pick): string {
  return p.kind === "node" ? p.ref : `${p.rule.kind}:${JSON.stringify(p.rule)}`;
}

function TreeLevel({ load, parent, depth, activeKey, onPick, token, onLoaded, emptyNote }: {
  load: Loader;
  parent: string | null;
  depth: number;
  activeKey: string | null;
  onPick: (p: Pick, newTab: boolean) => void;
  token: number;
  /** The top level's items once loaded (the section's count in its heading). */
  onLoaded?: (items: Item[]) => void;
  /** What an empty top level says (a fresh library): what goes here and how. */
  emptyNote?: string;
}) {
  const [items, setItems] = useState<Item[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [dropOn, setDropOn] = useState<string | null>(null);
  const onDropPhotos = useContext(DropContext);
  const [open, setOpen] = useState<Set<string>>(new Set());
  const seeded = useRef(new Set<string>());

  useEffect(() => {
    let live = true;
    load(parent)
      .then((x) => {
        if (!live) return;
        setItems(x);
        onLoaded?.(x);
        // a folding line's open state: remembered, else its start state (once per line)
        const fresh = x.filter((it) => it.hasChildren && it.foldId && !seeded.current.has(it.id));
        if (fresh.length) {
          const kept = readFolds();
          fresh.forEach((it) => seeded.current.add(it.id));
          setOpen((s) => {
            const n = new Set(s);
            for (const it of fresh) if (kept[it.foldId!] ?? it.startOpen) n.add(it.id);
            return n;
          });
        }
      })
      .catch((e) => live && setError(e?.plain ?? String(e)));
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [load, parent, token]);

  if (error) return <div className="tree-note muted" style={{ paddingLeft: 12 + depth * 14 }}>{error}</div>;
  if (!items) return <div className="tree-note muted" style={{ paddingLeft: 12 + depth * 14 }}>Loading…</div>;
  if (!items.length && depth === 0) return <div className="tree-note muted">{emptyNote ?? "Nothing here yet."}</div>;

  const toggle = (it: Item) =>
    setOpen((s) => {
      const n = new Set(s);
      if (n.has(it.id)) n.delete(it.id);
      else n.add(it.id);
      if (it.foldId) saveFold(it.foldId, n.has(it.id));
      return n;
    });

  return (
    <ul className="tree" role={depth === 0 ? "tree" : "group"}>
      {items.map((it) => {
        const isOpen = open.has(it.id);
        const active = activeKey !== null && ((it.pick && activeKey === pickKey(it.pick)) || (it.activeKey !== undefined && activeKey === it.activeKey));
        return (
          <li key={it.id} role="treeitem" aria-expanded={it.hasChildren ? isOpen : undefined} aria-selected={!!active} className={it.divider ? "tree-divider" : undefined}>
            <div
              className={`node${active ? " active" : ""}${dropOn === it.id ? " drop" : ""}`}
              style={{ paddingLeft: 6 + depth * 14 }}
              {...(it.dropTo && onDropPhotos
                ? {
                    title: `Drag photos here to put them in ${it.dropTo.words}`,
                    onDragOver: (e: React.DragEvent) => {
                      if (![...e.dataTransfer.types].includes(DRAG_PHOTOS)) return;
                      e.preventDefault();
                      setDropOn(it.id);
                    },
                    onDragLeave: () => setDropOn((d) => (d === it.id ? null : d)),
                    onDrop: (e: React.DragEvent) => {
                      e.preventDefault();
                      setDropOn(null);
                      try {
                        const ids = JSON.parse(e.dataTransfer.getData(DRAG_PHOTOS) || "[]") as number[];
                        if (ids.length) onDropPhotos(it.dropTo!, ids);
                      } catch {
                        /* not photos */
                      }
                    },
                  }
                : {})}
            >
              <button
                className="node-chev"
                aria-label={it.hasChildren ? (isOpen ? `Fold ${it.label}` : `Open ${it.label}`) : undefined}
                tabIndex={it.hasChildren ? 0 : -1}
                onClick={() => it.hasChildren && toggle(it)}
              >
                {it.hasChildren ? isOpen ? <ChevronDown size={12} aria-hidden="true" /> : <ChevronRight size={12} aria-hidden="true" /> : ""}
              </button>
              <button
                className={`node-label${it.run && !it.opens ? " node-action" : ""}`}
                onClick={(e: MouseEvent) => {
                  if (it.openOnPick && it.hasChildren && !isOpen) toggle(it);
                  if (it.run) it.run();
                  else if (it.pick) onPick(it.pick, e.ctrlKey || e.metaKey);
                  else if (it.hasChildren) toggle(it);
                }}
                onAuxClick={(e: MouseEvent) => e.button === 1 && it.pick && onPick(it.pick, true)}
              >
                {it.icon !== undefined && <span className="node-icon">{it.icon}</span>}
                <span className="node-text" title={it.label}>{it.label}</span>
                {it.extra}
                {it.count !== undefined && <span className="count">{it.count.toLocaleString()}</span>}
              </button>
            </div>
            {it.note && (
              <div className="tree-note node-note muted" style={{ paddingLeft: 40 + depth * 14 }}>
                {it.note}
              </div>
            )}
            {it.hasChildren && isOpen && (
              <TreeLevel load={load} parent={it.id} depth={depth + 1} activeKey={activeKey} onPick={onPick} token={token} />
            )}
          </li>
        );
      })}
    </ul>
  );
}

const treeLoader =
  (tree: TreeName, icon?: (ref: string, depth: number) => ReactNode): Loader =>
  async (parent) => {
    const page = await call("filters/list_tree_nodes", { tree, parent_ref: parent, page_size: 500 });
    return page.items.map((n) => ({
      id: n.node_ref,
      label: n.label,
      count: n.count,
      hasChildren: n.has_children,
      icon: icon?.(n.node_ref, parent === null ? 0 : 1),
      pick: { kind: "node", ref: n.node_ref, label: n.label },
    }));
  };

/** The engine's library lines (All photos, Recent imports, …); none when they cannot be read. */
async function libraryNodes() {
  try {
    return (await call("filters/list_tree_nodes", { tree: "library", parent_ref: null, page_size: 500 })).items;
  } catch {
    return [];
  }
}

/** Every photo, those still in Needs review too (CC-010): the All photos line. */
const ALL_PHOTOS = { kind: "node", ref: "library:all", label: "All photos" } satisfies Pick;
const JUST_IMPORTED = { kind: "node", ref: "library:recent", label: "Just imported" } satisfies Pick;
const NO_PLACE = { kind: "node", ref: "library:no_place", label: "No place yet" } satisfies Pick;

/**
 * The Needs review lists as the boards show them: the four date levels first, with their numbered
 * badges and names (2 Quick review, 3 Not sure, 4 Problems, 5 No idea), then Before 1900 and
 * the other lists below a thin line, each with its icon. The engine's own names are kept in the
 * title so they can still be found.
 */
const REVIEW_NAMES: Record<string, { label: string; level?: number; icon?: ReactNode; order: number }> = {
  "Level 2 dates": { label: "Quick review", level: 2, order: 1 },
  "Level 3 dates": { label: "Not sure", level: 3, order: 2 },
  "Level 4 dates": { label: "Problems", level: 4, order: 3 },
  "Level 5 dates": { label: "No idea", level: 5, order: 4 },
  "Before 1900": { label: "Before 1900", icon: <Calendar size={ICON} aria-hidden="true" />, order: 5 },
  "Needs a date": { label: "Needs a date", icon: <CalendarX2 size={ICON} aria-hidden="true" />, order: 6 },
  Problems: { label: "Dates that look wrong", icon: <Calendar size={ICON} aria-hidden="true" />, order: 7 },
  "Places disagree": { label: "Places disagree", icon: <MapPin size={ICON} aria-hidden="true" />, order: 10 },
  "Notes files disagree": { label: "Notes files disagree", icon: <Info size={ICON} aria-hidden="true" />, order: 11 },
  Duplicates: { label: "Duplicates", icon: <Copy size={ICON} aria-hidden="true" />, order: 12 },
  "Similar photos": { label: "Similar photos", icon: <Images size={ICON} aria-hidden="true" />, order: 13 },
  "Underwater check": { label: "Underwater check", icon: <Waves size={ICON} aria-hidden="true" />, order: 14 },
};

/** The engine's Needs review lists, named and ordered as the boards show them. */
async function needsReviewItems(): Promise<(Item & { order: number; engineLabel: string })[]> {
  const page = await call("filters/list_tree_nodes", { tree: "needs_review", parent_ref: null, page_size: 500 });
  const items = page.items.map((n, i) => {
    const known = REVIEW_NAMES[n.label];
    const item: Item & { order: number; engineLabel: string } = {
      id: n.node_ref,
      engineLabel: n.label,
      label: known?.label ?? n.label,
      count: n.count,
      hasChildren: false,
      order: known?.order ?? 20 + i,
      icon: known?.level ? (
        <span className={`level-chip level-${known.level}`} aria-hidden="true">
          {known.level}
        </span>
      ) : (
        known?.icon ?? <Check size={ICON} aria-hidden="true" />
      ),
      pick: { kind: "node", ref: n.node_ref, label: known?.label ?? n.label },
    };
    return item;
  });
  items.sort((a, b) => a.order - b.order);
  return items;
}

/** The date levels a Needs review count adds up (the photos waiting for a date answer). */
const DATE_LEVELS = /^Level [2-5] dates$/;

/** Which optional features are on (Settings › Features); unknown ones count as on. */
type FeatureOn = (f: Feature) => boolean;

const menu = (command: string) => () => window.dispatchEvent(new CustomEvent("pyphoto:menu", { detail: command }));

/**
 * Review: Just imported (the photos of the recent imports, each import below it), Needs review
 * (opens Needs review; its lists below it: the date levels, then Before 1900 and the others below
 * a thin line; Needs a date there holds every undated photo), Duplicates, Similar photos,
 * Location review, then Trash (Marked with Red X, Delete vault). Duplicates and Similar photos have their own lines, so they
 * are not repeated under Needs review.
 */
const reviewLoader =
  (on: FeatureOn): Loader =>
  async (parent) => {
    if (parent === JUST_IMPORTED.ref) return LOADERS.library(parent);
    if (parent === "review:needs") {
      const items = (await needsReviewItems()).filter(
        (it) => it.engineLabel !== "Duplicates" && it.engineLabel !== "Similar photos" && (on("map_places") || it.engineLabel !== "Places disagree"),
      );
      const firstOther = items.find((it) => it.order >= 10);
      if (firstOther && firstOther !== items[0]) firstOther.divider = true;
      return items;
    }
    if (parent === "review:trash") {
      const { marked, vault } = await trashCounts();
      return [
        { id: "trash:red_x", label: "Marked with Red X", count: marked, hasChildren: false, icon: <X size={ICON} aria-hidden="true" />, pick: { kind: "node", ref: "flag:red_x", label: "Marked with Red X" } },
        { id: "trash:vault", label: "Delete vault", count: vault, hasChildren: false, icon: <Trash2 size={ICON} aria-hidden="true" />, run: menu("file.delete-vault"), opens: true },
      ];
    }
    const [lists, trash, library] = await Promise.all([needsReviewItems().catch(() => []), trashCounts(), libraryNodes()]);
    const node = (label: string) => lists.find((it) => it.engineLabel === label);
    const waiting = lists.filter((it) => DATE_LEVELS.test(it.engineLabel)).reduce((n, it) => n + (it.count ?? 0), 0);
    const dup = node("Duplicates");
    const similar = node("Similar photos");
    const recent = library.find((n) => n.node_ref === JUST_IMPORTED.ref);
    const items: Item[] = [
      {
        id: JUST_IMPORTED.ref, label: JUST_IMPORTED.label, count: recent?.count, hasChildren: recent?.has_children ?? false,
        foldId: "side.review.recent", icon: <Download size={ICON} aria-hidden="true" />, pick: JUST_IMPORTED,
      },
      {
        id: "review:needs", label: "Needs review", count: waiting, hasChildren: true, startOpen: true, foldId: "side.review.needs",
        icon: <ClipboardCheck size={ICON} aria-hidden="true" />, run: menu("actions.needs-review"), opens: true,
      },
      { id: "review:duplicates", label: "Duplicates", count: dup?.count, hasChildren: false, icon: <Copy size={ICON} aria-hidden="true" />, run: menu("actions.duplicates"), opens: true, activeKey: dup?.id },
    ];
    if (on("similar_photos")) {
      items.push({ id: "review:similar", label: "Similar photos", count: similar?.count, hasChildren: false, icon: <Images size={ICON} aria-hidden="true" />, run: menu("review.similar"), opens: true, activeKey: "review:similar" });
    }
    if (on("map_places")) {
      items.push({ id: "review:location", label: "Location review", hasChildren: false, icon: <MapPin size={ICON} aria-hidden="true" />, run: menu("review.location"), opens: true });
      // CC-096: every photo without an approved place (a suggestion is not a place), to find them and decide.
      const noPlace = library.find((n) => n.node_ref === NO_PLACE.ref);
      items.push({
        id: NO_PLACE.ref, label: NO_PLACE.label, count: noPlace?.count, hasChildren: false, icon: <MapPinOff size={ICON} aria-hidden="true" />,
        pick: NO_PLACE,
      });
    }
    items.push({ id: "review:trash", label: "Trash", count: trashTotal(trash), hasChildren: true, foldId: "side.review.trash", icon: <Trash2 size={ICON} aria-hidden="true" />, note: trashWords(trash) });
    return items;
  };

export interface TrashCounts {
  marked: number | undefined;
  vault: number | undefined;
}

/**
 * The Trash window's two counts, from the same engine calls the window lists: "Marked to delete"
 * (ratings.list_red_x_photos) and "In the vault" (vault.list_deleted_photos). Each is unknown when it
 * cannot be read. The sidebar loads them again after every change (PhotoReview's sideToken).
 */
export async function trashCounts(): Promise<TrashCounts> {
  const [marked, vault] = await Promise.all([
    call("ratings/list_red_x_photos", { page_size: 1 }).then((r) => r.count, () => undefined),
    call("vault/list_deleted_photos", { page_size: 1 }).then((p) => p.total ?? undefined, () => undefined),
  ]);
  return { marked, vault };
}

/** What the Trash line's number is made of, in plain words: "2 marked to delete, 1 deleted (you can bring it back)". */
export function trashWords(t: TrashCounts): string {
  const parts: string[] = [];
  if (t.marked) parts.push(`${t.marked.toLocaleString()} marked to delete`);
  if (t.vault) parts.push(`${t.vault.toLocaleString()} deleted (you can bring ${t.vault === 1 ? "it" : "them"} back)`);
  return parts.join(", ");
}

/** The Trash line: everything the Trash window holds, both sections. */
export function trashTotal(t: TrashCounts): number | undefined {
  return t.marked === undefined && t.vault === undefined ? undefined : (t.marked ?? 0) + (t.vault ?? 0);
}

/** The whole world, for the Map line's count of photos with a place. */
const WORLD = { south: -90, west: -180, north: 90, east: 180 };

/** An album that copies to a frame or folder: photos not there yet, copies older than the photo, photos to take off. */
export interface ExportWaiting {
  add: number;
  update: number;
  remove: number;
}

async function exportStates(): Promise<Map<number, ExportWaiting>> {
  try {
    const page = await call("albumexport/list_exported_albums", { page_size: 500 });
    return new Map(page.items.filter((e) => e.enabled).map((e) => [e.album_id, { add: e.new, update: e.changed, remove: e.gone }]));
  } catch {
    return new Map();
  }
}

/** What waits, in words: "2 to add", "1 to update" (a copy is there, the photo has changed since), "3 to copy". */
export function exportWords(w: ExportWaiting): { short: string; full: string } | null {
  const parts = [w.add && `${w.add.toLocaleString()} to add`, w.update && `${w.update.toLocaleString()} to update`, w.remove && `${w.remove.toLocaleString()} to take off`].filter(Boolean) as string[];
  if (!parts.length) return null;
  return { short: parts.length === 1 ? parts[0] : `${(w.add + w.update + w.remove).toLocaleString()} to copy`, full: `Waiting for the next copy: ${parts.join(", ")}` };
}

function exportMark(waiting: ExportWaiting | undefined): ReactNode {
  if (waiting === undefined) return undefined;
  const words = exportWords(waiting);
  return !words ? (
    <span className="node-mark ok" title="The copy is up to date">
      <Upload size={11} aria-hidden="true" /> Up to date
    </span>
  ) : (
    <span className="node-mark waiting" title={words.full}>
      <Upload size={11} aria-hidden="true" /> {words.short}
    </span>
  );
}

const albumIcon = (membership: string, depth: number): ReactNode =>
  depth > 0 ? undefined : membership === "filter" ? <Filter size={ICON} aria-hidden="true" /> : <Square size={ICON} aria-hidden="true" />;

const lockMark = <span className="node-lock" title="Protected"><Lock size={12} aria-hidden="true" /></span>;

const LOADERS: Record<string, Loader> = {
  library: treeLoader("library"),
  archive_folders: treeLoader("archive_folders", (_r, depth) => (depth === 0 ? <Calendar size={ICON} aria-hidden="true" /> : undefined)),
  original_folders: treeLoader("original_folders", (_r, depth) => (depth === 0 ? <Folder size={ICON} aria-hidden="true" /> : undefined)),
  ratings_colours: treeLoader("ratings_colours", (ref) =>
    ref.startsWith("rating") ? <Star size={ICON} aria-hidden="true" /> : ref.startsWith("flag:red") ? <X size={ICON} aria-hidden="true" /> : <Palette size={ICON} aria-hidden="true" />,
  ),
  albums: async (parent) => {
    if (parent !== null && (parent.startsWith("af:") || TREE_ALBUMS.has(Number(parent)))) return albumFolderItems(parent);
    const [page, exports] = await Promise.all([
      call("albums/list_albums", { parent_id: parent === null ? null : Number(parent), include_filter_albums: true, page_size: 500 }),
      exportStates(),
    ]);
    page.items.forEach((a) => ALBUM_NAMES.set(a.album_id, a.name));
    const items: Item[] = page.items.map((a) => ({
      id: String(a.album_id),
      label: a.name,
      count: a.photo_count_with_sub_albums,
      hasChildren: a.has_children || isTreeAlbum(a, true),
      openOnPick: isTreeAlbum(a),
      dropTo: { albumId: a.album_id, folder: null, words: a.name },
      icon: albumIcon(a.membership, parent === null ? 0 : 1),
      extra: (
        <>
          {a.is_protected && lockMark}
          {exportMark(exports.get(a.album_id))}
        </>
      ),
      pick: { kind: "rule", label: a.name, inReview: true, rule: { type: "rule", kind: "in_album", album_ids: [a.album_id], include_sub_albums: true } },
    }));
    if (parent === null) {
      items.push({
        id: "new-album",
        label: "New album",
        hasChildren: false,
        icon: <Plus size={ICON} aria-hidden="true" />,
        run: () => window.dispatchEvent(new CustomEvent("pyphoto:menu", { detail: "albums.new" })),
      });
    }
    return items;
  },
  pinned: async () => {
    const page = await call("albums/list_pinned_albums", { page_size: 100 });
    return page.items.map((a) => ({
      id: `p${a.album_id}`,
      label: a.name,
      count: a.photo_count_with_sub_albums,
      hasChildren: false,
      dropTo: { albumId: a.album_id, folder: null, words: a.name },
      icon: albumIcon(a.membership, 0),
      extra: a.is_protected ? lockMark : undefined,
      pick: { kind: "rule", label: a.name, inReview: true, rule: { type: "rule", kind: "in_album", album_ids: [a.album_id], include_sub_albums: true } },
    }));
  },
  tags: async (parent) => {
    const page = await call("ratings/list_tags", { parent_path: parent, page_size: 500 });
    return page.items.map((t) => ({
      id: t.tag_path,
      label: t.name,
      count: t.count,
      hasChildren: t.has_children,
      icon: parent === null ? <Tag size={ICON} aria-hidden="true" /> : undefined,
      pick: { kind: "rule", label: t.name, inReview: true, rule: { type: "rule", kind: "tag", tag_paths: [t.tag_path], include_below: true } },
    }));
  },
};

/** A folder-tree album (CC-064): one smart album grouped by its folders; its folders show under it. */
const TREE_ALBUMS = new Map<number, string>();
function isTreeAlbum(a: { album_id: number; name: string; membership: string; group_by?: string[] | null }, remember = false): boolean {
  const yes = a.membership === "filter" && (a.group_by ?? []).includes("folder");
  if (yes && remember) TREE_ALBUMS.set(a.album_id, a.name);
  return yes;
}

/** The folders inside an album ("12") or inside one of its folders ("af:12:1957"), nested at every depth. */
async function albumFolderItems(parent: string): Promise<Item[]> {
  const [albumId, under] = parent.startsWith("af:") ? [Number(parent.split(":")[1]), parent.split(":").slice(2).join(":")] : [Number(parent), ""];
  const name = TREE_ALBUMS.get(albumId) ?? ALBUM_NAMES.get(albumId) ?? "the album";
  let folders: AlbumFolder[];
  try {
    folders = await call("albums/list_album_folders", { album_id: albumId });
  } catch {
    return [];
  }
  const depth = under ? under.split("/").length : 0;
  const low = under.toLocaleLowerCase();
  return folders
    .filter((f) => f.depth === depth + 1 && (!under || f.folder.toLocaleLowerCase().startsWith(low + "/")))
    .map((f) => {
      const words = [name, ...f.path].join(" › ");
      return {
        id: `af:${albumId}:${f.folder}`,
        label: f.name,
        count: f.total_count,
        hasChildren: f.has_children,
        icon: <Folder size={ICON} aria-hidden="true" />,
        dropTo: { albumId, folder: f.folder, words },
        pick: { kind: "rule", label: words, inReview: true, rule: { type: "rule", kind: "album_folder", album_ids: [albumId], folder: f.folder, include_below: true } },
      };
    });
}

/** What a section's heading counts once its top level is loaded: the photos waiting at a date level, or its items. */
function headingCount(key: string, items: Item[]): number | undefined {
  if (key === "review") return items.find((it) => it.id === "review:needs")?.count;
  if (key === "albums" || key === "tags") return items.filter((it) => !it.run && !it.uncounted).length;
  return undefined;
}

/** What an empty section says. */
const EMPTY_NOTES: Record<string, string> = {
  pinned: "No pinned albums. Pin an album on the Albums tab to keep it at the top here.",
  archive_folders: "No photos in the archive yet.",
  original_folders: "No imports yet: the folders photos came from show here.",
  tags: "No tags yet. Add tags to photos in the details panel.",
};

/** Sections closed at the start whose heading still shows its count (as the boards do). */
const COUNTED_CLOSED = ["tags"];

interface SectionDef {
  key: string;
  title: string;
  open: boolean;
  /** Hidden while this feature is switched off. */
  feature?: Feature;
}

/** Finding and viewing photos, below the All photos line; the Map line goes between Albums and Tags. */
const FIND: SectionDef[] = [
  { key: "pinned", title: "Pinned", open: true },
  { key: "archive_folders", title: "Folders", open: false },
  { key: "albums", title: "Albums", open: true },
];
const FIND_AFTER_MAP: SectionDef[] = [{ key: "tags", title: "Tags", open: false, feature: "tags" }];

/** Work: reviewing, rating and where photos came from. */
const WORK: SectionDef[] = [
  { key: "review", title: "Review", open: true },
  { key: "ratings_colours", title: "Ratings", open: false, feature: "ratings_labels" },
  { key: "original_folders", title: "Original folders", open: false },
];

/** The sections in order, as shown with these features (the All photos and Map lines are not sections). */
export function sidebarSections(on: FeatureOn = () => true): string[] {
  return [...FIND, ...FIND_AFTER_MAP, ...WORK].filter((s) => !s.feature || on(s.feature)).map((s) => s.title);
}

export function Sidebar({ activeKey, onPick, refreshToken: outerToken, onChanged }: Props) {
  const { notify, fail } = useNotices();
  const [moves, setMoves] = useState(0);
  const refreshToken = outerToken + moves * 100_000;
  /** Photos dropped on an album, or on a folder of a folder-tree album, go in by the put-in rules, as a
   * drop in the Albums tab does (CC-069, CC-073). */
  const dropPhotos = useCallback(
    async (to: NonNullable<Item["dropTo"]>, ids: number[]) => {
      const done = () => {
        setMoves((m) => m + 1);
        onChanged?.();
      };
      try {
        const target = await findTarget(to.albumId);
        if (!target) return notify(`${to.words} could not be found. It may have been removed.`, "warn");
        await putInAlbum(target, target.add_by === "folder" ? (to.folder ?? "") : null, ids, notify, fail, done);
      } catch (e) {
        fail(e, "Add to album");
      }
    },
    [notify, fail, onChanged],
  );
  const on = useFeatures();
  const pick = useCallback((p: Pick, newTab: boolean) => onPick(p, newTab), [onPick]);
  const [counts, setCounts] = useState<Record<string, number | undefined>>({});
  const [placed, setPlaced] = useState<number | undefined>(undefined);
  const [allCount, setAllCount] = useState<number | undefined>(undefined);
  const mapOn = on("map_places");
  const loaders = useMemo<Record<string, Loader>>(() => ({ ...LOADERS, review: reviewLoader(on) }), [on]);

  // The Map line's count: photos with a place (one summary call; no count when it cannot be read).
  useEffect(() => {
    if (!mapOn) return;
    let live = true;
    call("places/get_map_summary", { bounds: WORLD })
      .then((s) => live && setPlaced(s.photos_in_view))
      .catch(() => live && setPlaced(undefined));
    return () => {
      live = false;
    };
  }, [refreshToken, mapOn]);

  // The All photos line's count (none when it cannot be read).
  useEffect(() => {
    let live = true;
    void libraryNodes().then((nodes) => live && setAllCount(nodes.find((n) => n.node_ref === ALL_PHOTOS.ref)?.count));
    return () => {
      live = false;
    };
  }, [refreshToken]);

  // A closed section's count, before it is opened (its list is loaded only when opened).
  useEffect(() => {
    let live = true;
    for (const key of COUNTED_CLOSED) {
      LOADERS[key](null)
        .then((items) => live && setCounts((c) => ({ ...c, [key]: headingCount(key, items) })))
        .catch(() => undefined);
    }
    return () => {
      live = false;
    };
  }, [refreshToken]);

  const section = (s: SectionDef) => {
    if (s.feature && !on(s.feature)) return null;
    const n = counts[s.key];
    return (
      <Section key={s.key} id={`side.${s.key}`} title={s.title} defaultOpen={s.open} summary={n === undefined ? undefined : n.toLocaleString()}>
        <div className={`side-${s.key}`}>
          <TreeLevel
            load={loaders[s.key]}
            parent={null}
            depth={0}
            activeKey={activeKey}
            onPick={pick}
            token={refreshToken}
            emptyNote={EMPTY_NOTES[s.key]}
            onLoaded={(items) => setCounts((c) => ({ ...c, [s.key]: headingCount(s.key, items) }))}
          />
        </div>
      </Section>
    );
  };

  // Chosen when nothing narrower is: no other line, album, tag, search or Review screen.
  const allChosen = activeKey === ALL_PHOTOS.ref;
  return (
    <DropContext.Provider value={(to, ids) => void dropPhotos(to, ids)}>
    <nav className="sidebar" aria-label="Sidebar">
      <section className={`box side-link side-all${allChosen ? " active" : ""}`}>
        <div className="box-head">
          <button
            className="box-toggle"
            aria-current={allChosen ? "true" : undefined}
            onClick={(e: MouseEvent) => pick(ALL_PHOTOS, e.ctrlKey || e.metaKey)}
            onAuxClick={(e: MouseEvent) => e.button === 1 && pick(ALL_PHOTOS, true)}
          >
            <Images size={ICON} aria-hidden="true" />
            <span className="box-title">All photos</span>
          </button>
          {allCount !== undefined && (
            <span className="box-summary" title="Every photo in the archive">
              {allCount.toLocaleString()}
            </span>
          )}
        </div>
      </section>
      {FIND.map(section)}
      {mapOn && (
        <section className="box side-link">
          <div className="box-head">
            <button className="box-toggle" onClick={menu("view.map.all")} title="Every photo with a position, on the map">
              <MapPin size={ICON} aria-hidden="true" />
              <span className="box-title">Map</span>
            </button>
            {placed !== undefined && (
              <span className="box-summary" title="Photos with a place">
                {placed.toLocaleString()}
              </span>
            )}
          </div>
        </section>
      )}
      {FIND_AFTER_MAP.map(section)}
      <div className="side-divider" role="separator" aria-label="Work" />
      {WORK.map(section)}
    </nav>
    </DropContext.Provider>
  );
}

export { pickKey };
