/**
 * The sidebar (Spec 7, Sidebar): boxed, folding sections in this order: Pinned, Library,
 * Needs review, Archive folders, Original folders, Albums, Saved filters, Tags, Ratings and
 * colours, Map, Trash and duplicates. Each node shows its photo count; the sections used most
 * start open. Clicking a node shows its photos; Ctrl+click opens it in a new tab.
 */
import {
  Calendar, CalendarX2, Check, ChevronDown, ChevronRight, Copy, Download, Filter, Folder, Image, Images, Info, Lock,
  MapPin, Palette, Plus, Square, Star, Tag, Trash2, Upload, Waves, X,
} from "lucide-react";
import { useCallback, useEffect, useState, type MouseEvent, type ReactNode } from "react";
import { call } from "../api/client";
import { makeFilter } from "../api/filters";
import type { FilterRule, TreeName } from "../api/types";
import { useNotices } from "../state/notices";
import { Section } from "./Section";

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
  /** Listed but left out of the section heading's count (Saved filters: the system filters). */
  uncounted?: boolean;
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

  useEffect(() => {
    let live = true;
    load(parent)
      .then((x) => {
        if (!live) return;
        setItems(x);
        onLoaded?.(x);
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

  return (
    <ul className="tree" role={depth === 0 ? "tree" : "group"}>
      {items.map((it) => {
        const isOpen = open.has(it.id);
        const active = it.pick && activeKey === pickKey(it.pick);
        return (
          <li key={it.id} role="treeitem" aria-expanded={it.hasChildren ? isOpen : undefined} aria-selected={!!active} className={it.divider ? "tree-divider" : undefined}>
            <div className={`node${active ? " active" : ""}`} style={{ paddingLeft: 6 + depth * 14 }}>
              <button
                className="node-chev"
                aria-label={it.hasChildren ? (isOpen ? `Fold ${it.label}` : `Open ${it.label}`) : undefined}
                tabIndex={it.hasChildren ? 0 : -1}
                onClick={() => {
                  if (!it.hasChildren) return;
                  setOpen((s) => {
                    const n = new Set(s);
                    if (n.has(it.id)) n.delete(it.id);
                    else n.add(it.id);
                    return n;
                  });
                }}
              >
                {it.hasChildren ? isOpen ? <ChevronDown size={12} aria-hidden="true" /> : <ChevronRight size={12} aria-hidden="true" /> : ""}
              </button>
              <button
                className={`node-label${it.run ? " node-action" : ""}`}
                onClick={(e: MouseEvent) => (it.run ? it.run() : it.pick && onPick(it.pick, e.ctrlKey || e.metaKey))}
                onAuxClick={(e: MouseEvent) => e.button === 1 && it.pick && onPick(it.pick, true)}
              >
                {it.icon !== undefined && <span className="node-icon">{it.icon}</span>}
                <span className="node-text">{it.label}</span>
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

const LIBRARY_ICONS: Record<string, ReactNode> = {
  "library:all": <Image size={ICON} aria-hidden="true" />,
  "library:recent": <Download size={ICON} aria-hidden="true" />,
  "library:undated": <CalendarX2 size={ICON} aria-hidden="true" />,
};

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

const needsReviewLoader: Loader = async () => {
  const page = await call("filters/list_tree_nodes", { tree: "needs_review", parent_ref: null, page_size: 500 });
  const items = page.items.map((n, i) => {
    const known = REVIEW_NAMES[n.label];
    const item: Item & { order: number } = {
      id: n.node_ref,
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
  const firstOther = items.find((it) => it.order >= 10);
  if (firstOther) firstOther.divider = true;
  return items;
};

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
  library: treeLoader("library", (ref, depth) => (depth === 0 ? LIBRARY_ICONS[ref] : undefined)),
  needs_review: needsReviewLoader,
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
    return page.items.map((f) => ({
      id: `filter:${f.filter_id}`,
      label: f.name,
      hasChildren: false,
      icon: <Filter size={ICON} aria-hidden="true" />,
      extra: f.is_system ? <span className="muted small">system</span> : undefined,
      uncounted: f.is_system,
      pick: { kind: "node", ref: `filter:${f.filter_id}`, label: f.name },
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
      pick: { kind: "rule", label: t.name, rule: { type: "rule", kind: "tag", tag_paths: [t.tag_path], include_below: true } },
    }));
  },
};

/** What a section's heading counts once its top level is loaded: the photos waiting at a date level, or its items. */
function headingCount(key: string, items: Item[]): number | undefined {
  if (key === "needs_review") {
    return items.filter((it) => /^(Quick review|Needs review|Problems|No idea)$/.test(it.label)).reduce((n, it) => n + (it.count ?? 0), 0);
  }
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

const SECTIONS: { key: string; title: string; open: boolean; icon?: string }[] = [
  { key: "pinned", title: "Pinned", open: true },
  { key: "library", title: "Library", open: true },
  { key: "needs_review", title: "Needs review", open: true },
  { key: "archive_folders", title: "Archive folders", open: false },
  { key: "original_folders", title: "Original folders", open: false },
  { key: "albums", title: "Albums", open: true },
  { key: "saved", title: "Saved filters", open: false },
  { key: "tags", title: "Tags", open: false },
  { key: "ratings_colours", title: "Ratings and colours", open: false },
];

const menu = (command: string) => () => window.dispatchEvent(new CustomEvent("pyphoto:menu", { detail: command }));

export function Sidebar({ activeKey, onPick, refreshToken }: Props) {
  useNotices();
  const pick = useCallback((p: Pick, newTab: boolean) => onPick(p, newTab), [onPick]);
  const [counts, setCounts] = useState<Record<string, number | undefined>>({});
  const [trash, setTrash] = useState<number | undefined>(undefined);

  useEffect(() => {
    let live = true;
    call("filters/list_photos", { filter: makeFilter([{ type: "rule", kind: "red_x" }]), page_size: 1 })
      .then((p) => live && setTrash(p.total ?? undefined))
      .catch(() => undefined);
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

  const trashItem = (label: string, icon: ReactNode, run: (e: MouseEvent) => void) => (
    <li>
      <div className="node" style={{ paddingLeft: 6 }}>
        <span className="node-chev" />
        <button className="node-label" onClick={run}>
          <span className="node-icon">{icon}</span>
          <span className="node-text">{label}</span>
        </button>
      </div>
    </li>
  );

  return (
    <nav className="sidebar" aria-label="Sidebar">
      {SECTIONS.map((s) => {
        const n = counts[s.key];
        return (
          <Section key={s.key} id={`side.${s.key}`} title={s.title} defaultOpen={s.open} summary={n === undefined ? undefined : n.toLocaleString()}>
            <TreeLevel
              load={LOADERS[s.key]}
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
      })}
      <section className="box side-link">
        <button className="box-toggle" onClick={menu("view.map")}>
          <MapPin size={ICON} aria-hidden="true" />
          <span className="box-title">Map</span>
        </button>
      </section>
      <Section id="side.trash" title="Trash and duplicates" defaultOpen={false} summary={trash === undefined ? undefined : trash.toLocaleString()}>
        <ul className="tree">
          {trashItem("Marked with Red X", <X size={ICON} aria-hidden="true" />, (e) => pick({ kind: "node", ref: "flag:red_x", label: "Marked with Red X" }, e.ctrlKey))}
          {trashItem("Duplicates", <Copy size={ICON} aria-hidden="true" />, menu("actions.duplicates"))}
          {trashItem("Delete vault", <Trash2 size={ICON} aria-hidden="true" />, menu("file.delete-vault"))}
        </ul>
      </Section>
    </nav>
  );
}

export { pickKey };
