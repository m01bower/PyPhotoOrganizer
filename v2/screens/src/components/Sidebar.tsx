/**
 * The sidebar (Spec 7, Sidebar): boxed, folding sections in this order: Pinned, Library,
 * Needs review, Archive folders, Original folders, Albums, Saved filters, Tags, Ratings and
 * colours, Map, Trash and duplicates. Each node shows its photo count; the sections used most
 * start open. Clicking a node shows its photos; Ctrl+click opens it in a new tab.
 */
import { useCallback, useEffect, useState, type MouseEvent, type ReactNode } from "react";
import { call } from "../api/client";
import type { FilterRule, TreeName } from "../api/types";
import { useNotices } from "../state/notices";
import { Section } from "./Section";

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

function TreeLevel({ load, parent, depth, activeKey, onPick, token }: {
  load: Loader;
  parent: string | null;
  depth: number;
  activeKey: string | null;
  onPick: (p: Pick, newTab: boolean) => void;
  token: number;
}) {
  const [items, setItems] = useState<Item[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState<Set<string>>(new Set());

  useEffect(() => {
    let live = true;
    load(parent)
      .then((x) => live && setItems(x))
      .catch((e) => live && setError(e?.plain ?? String(e)));
    return () => {
      live = false;
    };
  }, [load, parent, token]);

  if (error) return <div className="tree-note muted" style={{ paddingLeft: 12 + depth * 14 }}>{error}</div>;
  if (!items) return <div className="tree-note muted" style={{ paddingLeft: 12 + depth * 14 }}>Loading…</div>;
  if (!items.length && depth === 0) return <div className="tree-note muted">Nothing here yet.</div>;

  return (
    <ul className="tree" role={depth === 0 ? "tree" : "group"}>
      {items.map((it) => {
        const isOpen = open.has(it.id);
        const active = it.pick && activeKey === pickKey(it.pick);
        return (
          <li key={it.id} role="treeitem" aria-expanded={it.hasChildren ? isOpen : undefined} aria-selected={!!active}>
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
                {it.hasChildren ? (isOpen ? "⌄" : "›") : ""}
              </button>
              <button
                className="node-label"
                onClick={(e: MouseEvent) => it.pick && onPick(it.pick, e.ctrlKey || e.metaKey)}
                onAuxClick={(e: MouseEvent) => e.button === 1 && it.pick && onPick(it.pick, true)}
              >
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
  (tree: TreeName): Loader =>
  async (parent) => {
    const page = await call("filters/list_tree_nodes", { tree, parent_ref: parent, page_size: 500 });
    return page.items.map((n) => ({
      id: n.node_ref,
      label: n.label,
      count: n.count,
      hasChildren: n.has_children,
      pick: { kind: "node", ref: n.node_ref, label: n.label },
    }));
  };

const LOADERS: Record<string, Loader> = {
  library: treeLoader("library"),
  needs_review: treeLoader("needs_review"),
  archive_folders: treeLoader("archive_folders"),
  original_folders: treeLoader("original_folders"),
  ratings_colours: treeLoader("ratings_colours"),
  albums: async (parent) => {
    const page = await call("albums/list_albums", { parent_id: parent === null ? null : Number(parent), include_filter_albums: true, page_size: 500 });
    return page.items.map((a) => ({
      id: String(a.album_id),
      label: a.name,
      count: a.photo_count,
      hasChildren: a.has_children,
      extra: a.is_protected ? <span className="muted" title="Protected">🔒</span> : undefined,
      pick: { kind: "rule", label: a.name, rule: { type: "rule", kind: "in_album", album_ids: [a.album_id], include_sub_albums: true } },
    }));
  },
  pinned: async () => {
    const page = await call("albums/list_pinned_albums", { page_size: 100 });
    return page.items.map((a) => ({
      id: `p${a.album_id}`,
      label: a.name,
      count: a.photo_count,
      hasChildren: false,
      pick: { kind: "rule", label: a.name, rule: { type: "rule", kind: "in_album", album_ids: [a.album_id], include_sub_albums: true } },
    }));
  },
  saved: async () => {
    const page = await call("filters/list_saved_filters", { page_size: 500 });
    return page.items.map((f) => ({
      id: `filter:${f.filter_id}`,
      label: f.name,
      hasChildren: false,
      extra: f.is_system ? <span className="muted small">system</span> : undefined,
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
      pick: { kind: "rule", label: t.name, rule: { type: "rule", kind: "tag", tag_paths: [t.tag_path], include_below: true } },
    }));
  },
};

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

export function Sidebar({ activeKey, onPick, refreshToken }: Props) {
  const { notify } = useNotices();
  const pick = useCallback((p: Pick, newTab: boolean) => onPick(p, newTab), [onPick]);
  return (
    <nav className="sidebar" aria-label="Sidebar">
      {SECTIONS.map((s) => (
        <Section key={s.key} id={`side.${s.key}`} title={s.title} defaultOpen={s.open}>
          <TreeLevel load={LOADERS[s.key]} parent={null} depth={0} activeKey={activeKey} onPick={pick} token={refreshToken} />
        </Section>
      ))}
      <Section
        id="side.map"
        title={
          <span onClick={() => notify("The map is not built in the screens yet.")}>
            ⌖ Map
          </span>
        }
        defaultOpen={false}
      />
      <Section id="side.trash" title="Trash and duplicates" defaultOpen={false}>
        <ul className="tree">
          <li>
            <div className="node" style={{ paddingLeft: 6 }}>
              <span className="node-chev" />
              <button className="node-label" onClick={(e) => pick({ kind: "node", ref: "flag:red_x", label: "Marked with Red X" }, e.ctrlKey)}>
                <span className="node-text">Marked with Red X</span>
              </button>
            </div>
          </li>
          <li>
            <div className="node" style={{ paddingLeft: 6 }}>
              <span className="node-chev" />
              <button className="node-label" onClick={() => notify("The delete vault and duplicate review are not built in the screens yet.")}>
                <span className="node-text">Delete vault</span>
              </button>
            </div>
          </li>
        </ul>
      </Section>
    </nav>
  );
}

export { pickKey };
