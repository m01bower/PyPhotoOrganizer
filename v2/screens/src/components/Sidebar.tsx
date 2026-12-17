/**
 * The sidebar (Spec 7, Sidebar): boxed, folding sections in two groups by how they are used (the
 * operator's order, which overrides the boards'), with a thin line between them:
 * - finding and viewing photos: the All photos line (every photo, chosen when nothing narrower is),
 *   Pinned, Folders, Albums, Map, Tags;
 * - work: Review (Just imported with the recent imports, Needs review with its date levels,
 *   Duplicates, Similar photos, Location review, Trash), Ratings, Saved filters, Original folders.
 * Each node shows its photo count; Pinned, Albums and Review start open. Clicking a node
 * shows its photos; Ctrl+click opens it in a new tab. A Review line opens its screen (the sidebar is
 * the Review screens' only home; there are no menus). Saved filters ends with "Manage saved
 * filters…". Features switched off in Settings › Features hide their sections and lines.
 */
import {
  Calendar, CalendarX2, Check, ChevronDown, ChevronRight, ClipboardCheck, Copy, Download, Filter, Folder, Images, Info, Lock,
  MapPin, Palette, Plus, Settings2, Square, Star, Tag, Trash2, Upload, Waves, X,
} from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState, type MouseEvent, type ReactNode } from "react";
import { call } from "../api/client";
import { makeFilter } from "../api/filters";
import type { Feature, FilterRule, TreeName } from "../api/types";
import { FEATURES_CHANGED } from "../settings/holidaysFeature";
import { useNotices } from "../state/notices";
import { Section, readFolds, saveFold } from "./Section";

const ICON = 14;

export type Pick =
  | { kind: "node"; ref: string; label: string }
  | { kind: "rule"; rule: FilterRule; label: string };

interface Item {
  id: string;
  label: string;
  count?: number;
  hasChildren: boolean;
  pick?: Pick;
  extra?: ReactNode;
  /** Shown before the label: a line icon or a numbered level badge. */
  icon?: ReactNode;
  /** A thin line above this item (Needs review: the date levels, then the other lists). */
  divider?: boolean;
  /** A plain action instead of a pick (Albums: New album). */
  run?: () => void;
  /** The action opens a screen (the Review lines): drawn as an ordinary line, not as an action. */
  opens?: boolean;
  /** Listed but left out of the section heading's count (Saved filters: the system filters). */
  uncounted?: boolean;
  /** A folding line open at the start (Review › Needs review), remembered under foldId. */
  startOpen?: boolean;
  foldId?: string;
  /** Shown as chosen when this is the active key (a run line whose screen shows a sidebar list). */
  activeKey?: string;
}

type Loader = (parent: string | null) => Promise<Item[]>;

interface Props {
  activeKey: string | null;
  onPick: (p: Pick, newTab: boolean) => void;
  /** Changes when marks or dates change, so counts are fetched again. */
  refreshToken: number;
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
            <div className={`node${active ? " active" : ""}`} style={{ paddingLeft: 6 + depth * 14 }}>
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
                onClick={(e: MouseEvent) => (it.run ? it.run() : it.pick ? onPick(it.pick, e.ctrlKey || e.metaKey) : it.hasChildren && toggle(it))}
                onAuxClick={(e: MouseEvent) => e.button === 1 && it.pick && onPick(it.pick, true)}
              >
                {it.icon !== undefined && <span className="node-icon">{it.icon}</span>}
                <span className="node-text" title={it.label}>{it.label}</span>
                {it.extra}
                {it.count !== undefined && <span className="count">{it.count.toLocaleString()}</span>}
              </button>
            </div>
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

/**
 * The Needs review lists as the boards show them: the four date levels first, with their numbered
 * badges and names (2 Quick review, 3 Needs review, 4 Problems, 5 No idea), then Before 1900 and
 * the other lists below a thin line, each with its icon. The engine's own names are kept in the
 * title so they can still be found.
 */
const REVIEW_NAMES: Record<string, { label: string; level?: number; icon?: ReactNode; order: number }> = {
  "Level 2 dates": { label: "Quick review", level: 2, order: 1 },
  "Level 3 dates": { label: "Needs review", level: 3, order: 2 },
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

function useFeatures(): FeatureOn {
  const [off, setOff] = useState<Set<Feature>>(new Set());
  useEffect(() => {
    let live = true;
    const load = () =>
      call("settings/get_features", {})
        .then((fs) => live && setOff(new Set(fs.filter((f) => !f.on).map((f) => f.feature))))
        .catch(() => undefined); // unknown: show everything
    void load();
    window.addEventListener(FEATURES_CHANGED, load);
    return () => {
      live = false;
      window.removeEventListener(FEATURES_CHANGED, load);
    };
  }, []);
  return useCallback((f: Feature) => !off.has(f), [off]);
}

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
      const redX = await redXCount();
      return [
        { id: "trash:red_x", label: "Marked with Red X", count: redX, hasChildren: false, icon: <X size={ICON} aria-hidden="true" />, pick: { kind: "node", ref: "flag:red_x", label: "Marked with Red X" } },
        { id: "trash:vault", label: "Delete vault", hasChildren: false, icon: <Trash2 size={ICON} aria-hidden="true" />, run: menu("file.delete-vault"), opens: true },
      ];
    }
    const [lists, redX, library] = await Promise.all([needsReviewItems().catch(() => []), redXCount(), libraryNodes()]);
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
      items.push({ id: "review:similar", label: "Similar photos", count: similar?.count, hasChildren: false, icon: <Images size={ICON} aria-hidden="true" />, run: menu("review.similar"), opens: true });
    }
    if (on("map_places")) {
      items.push({ id: "review:location", label: "Location review", hasChildren: false, icon: <MapPin size={ICON} aria-hidden="true" />, run: menu("review.location"), opens: true });
    }
    items.push({ id: "review:trash", label: "Trash", count: redX, hasChildren: true, foldId: "side.review.trash", icon: <Trash2 size={ICON} aria-hidden="true" /> });
    return items;
  };

/** How many photos are marked with a red X (the Trash's count); unknown when it cannot be read. */
async function redXCount(): Promise<number | undefined> {
  try {
    const p = await call("filters/list_photos", { filter: makeFilter([{ type: "rule", kind: "red_x" }]), page_size: 1 });
    return p.total ?? undefined;
  } catch {
    return undefined;
  }
}

/** The whole world, for the Map line's count of photos with a place. */
const WORLD = { south: -90, west: -180, north: 90, east: 180 };

/** Albums that copy to a frame or folder: "Up to date", or how many photos wait to go. */
async function exportStates(): Promise<Map<number, number>> {
  try {
    const page = await call("albumexport/list_exported_albums", { page_size: 500 });
    return new Map(page.items.filter((e) => e.enabled).map((e) => [e.album_id, e.new + e.changed + e.gone]));
  } catch {
    return new Map();
  }
}

function exportMark(waiting: number | undefined): ReactNode {
  if (waiting === undefined) return undefined;
  return waiting === 0 ? (
    <span className="node-mark ok" title="The copy is up to date">
      <Upload size={11} aria-hidden="true" /> Up to date
    </span>
  ) : (
    <span className="node-mark waiting" title="Photos waiting to be copied">
      <Upload size={11} aria-hidden="true" /> {waiting.toLocaleString()} to add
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
    const [page, exports] = await Promise.all([
      call("albums/list_albums", { parent_id: parent === null ? null : Number(parent), include_filter_albums: true, page_size: 500 }),
      exportStates(),
    ]);
    const items: Item[] = page.items.map((a) => ({
      id: String(a.album_id),
      label: a.name,
      count: a.photo_count,
      hasChildren: a.has_children,
      icon: albumIcon(a.membership, parent === null ? 0 : 1),
      extra: (
        <>
          {a.is_protected && lockMark}
          {exportMark(exports.get(a.album_id))}
        </>
      ),
      pick: { kind: "rule", label: a.name, rule: { type: "rule", kind: "in_album", album_ids: [a.album_id], include_sub_albums: true } },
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
      count: a.photo_count,
      hasChildren: false,
      icon: albumIcon(a.membership, 0),
      extra: a.is_protected ? lockMark : undefined,
      pick: { kind: "rule", label: a.name, rule: { type: "rule", kind: "in_album", album_ids: [a.album_id], include_sub_albums: true } },
    }));
  },
  saved: async () => {
    const page = await call("filters/list_saved_filters", { page_size: 500 });
    const items: Item[] = page.items.map((f) => ({
      id: `filter:${f.filter_id}`,
      label: f.name,
      hasChildren: false,
      icon: <Filter size={ICON} aria-hidden="true" />,
      extra: f.is_system ? <span className="muted small">system</span> : undefined,
      uncounted: f.is_system,
      pick: { kind: "node", ref: `filter:${f.filter_id}`, label: f.name },
    }));
    items.push({ id: "saved:manage", label: "Manage saved filters…", hasChildren: false, icon: <Settings2 size={ICON} aria-hidden="true" />, run: menu("filters.saved") });
    return items;
  },
  tags: async (parent) => {
    const page = await call("ratings/list_tags", { parent_path: parent, page_size: 500 });
    return page.items.map((t) => ({
      id: t.tag_path,
      label: t.name,
      count: t.count,
      hasChildren: t.has_children,
      icon: parent === null ? <Tag size={ICON} aria-hidden="true" /> : undefined,
      pick: { kind: "rule", label: t.name, rule: { type: "rule", kind: "tag", tag_paths: [t.tag_path], include_below: true } },
    }));
  },
};

/** What a section's heading counts once its top level is loaded: the photos waiting at a date level, or its items. */
function headingCount(key: string, items: Item[]): number | undefined {
  if (key === "review") return items.find((it) => it.id === "review:needs")?.count;
  if (key === "albums" || key === "saved" || key === "tags") return items.filter((it) => !it.run && !it.uncounted).length;
  return undefined;
}

/** What an empty section says. */
const EMPTY_NOTES: Record<string, string> = {
  pinned: "No pinned albums. Pin an album in the album editor to keep it at the top here.",
  archive_folders: "No photos in the archive yet.",
  original_folders: "No imports yet: the folders photos came from show here.",
  saved: "No saved filters. Set a filter on the bar, then Save.",
  tags: "No tags yet. Add tags to photos in the details panel.",
};

/** Sections closed at the start whose heading still shows its count (as the boards do). */
const COUNTED_CLOSED = ["saved", "tags"];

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

/** Work: reviewing, rating, saved filters and where photos came from. */
const WORK: SectionDef[] = [
  { key: "review", title: "Review", open: true },
  { key: "ratings_colours", title: "Ratings", open: false, feature: "ratings_labels" },
  { key: "saved", title: "Saved filters", open: false },
  { key: "original_folders", title: "Original folders", open: false },
];

/** The sections in order, as shown with these features (the All photos and Map lines are not sections). */
export function sidebarSections(on: FeatureOn = () => true): string[] {
  return [...FIND, ...FIND_AFTER_MAP, ...WORK].filter((s) => !s.feature || on(s.feature)).map((s) => s.title);
}

export function Sidebar({ activeKey, onPick, refreshToken }: Props) {
  useNotices();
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
      </Section>
    );
  };

  // Chosen when nothing narrower is: no other line, album, tag, search or Review screen.
  const allChosen = activeKey === ALL_PHOTOS.ref;
  return (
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
            <button className="box-toggle" onClick={menu("view.map")}>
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
  );
}

export { pickKey };
