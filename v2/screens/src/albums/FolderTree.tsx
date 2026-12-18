/**
 * A folder-tree album's folders, as the tree on the drive (Spec 3, Imported folder trees become albums;
 * CC-064): under the album in the Albums tab's list, each folder by its own name only ("Xmas › 2025"),
 * opened and closed with its arrow; clicking a folder shows its photos and those of the folders inside it.
 * The engine gives the folders (filters.list_photo_groups grouped by "folder"); no album is made per folder.
 */
import { ChevronDown, ChevronRight, Folder, FolderOpen } from "lucide-react";
import { useEffect, useState } from "react";
import { call } from "../api/client";
import { FILTER_VERSION } from "../api/filters";
import type { AlbumDetail, Filter, PhotoGroup } from "../api/types";

export interface FolderNode {
  /** The folder itself (the engine's group key): used only to ask for its photos. */
  key: string;
  name: string;
  depth: number;
  /** Photos in this folder and every folder inside it. */
  count: number;
  hasChildren: boolean;
  /** The names from the album's top folder down to this one. */
  path: string[];
}

/** The engine's folder headings as tree nodes. A top folder that holds photos itself comes back as one
 * heading above the rest: when it is the album's own folder (same name), its folders are shown directly
 * under the album instead. */
export function folderNodes(groups: PhotoGroup[], albumName: string): FolderNode[] {
  let gs = groups.filter((g) => g.keys[0] !== "none");
  const roots = gs.filter((g) => g.level === 1);
  if (roots.length === 1 && roots[0].label.toLocaleLowerCase() === albumName.toLocaleLowerCase() && gs.length > 1) {
    gs = gs.slice(1).map((g) => ({ ...g, level: g.level - 1 }));
  }
  const out: FolderNode[] = [];
  const trail: string[] = [];
  gs.forEach((g, i) => {
    trail.length = g.level - 1;
    trail.push(g.label);
    let count = g.count;
    for (let j = i + 1; j < gs.length && gs[j].level > g.level; j++) count += gs[j].count;
    out.push({ key: g.keys[0], name: g.label, depth: g.level, count, hasChildren: i + 1 < gs.length && gs[i + 1].level > g.level, path: [...trail] });
  });
  return out;
}

/** The album's photos in one folder and the folders inside it. */
export function folderFilter(base: Filter, node: FolderNode): Filter {
  return {
    version: FILTER_VERSION,
    include_in_review: base.include_in_review,
    root: {
      type: "group",
      negate: false,
      items: [
        { join: "and", node: base.root },
        { join: "and", node: { type: "rule", kind: "original_folder", folder: node.key } },
      ],
    },
  } as Filter;
}

export function useFolderTree(album: AlbumDetail | null, version: number): FolderNode[] {
  const [nodes, setNodes] = useState<FolderNode[]>([]);
  const id = album?.is_folder_tree ? album.album_id : null;
  const name = album?.name ?? "";
  useEffect(() => {
    setNodes([]);
    if (id === null) return;
    let live = true;
    const filter = {
      version: FILTER_VERSION,
      include_in_review: true,
      root: { type: "group", negate: false, items: [{ join: "and", node: { type: "rule", kind: "in_album", album_ids: [id] } }] },
    } as Filter;
    call("filters/list_photo_groups", { filter, group_by: ["folder"], page_size: 1000 })
      .then((r) => live && setNodes(folderNodes(r.groups.items, name)))
      .catch(() => live && setNodes([]));
    return () => {
      live = false;
    };
  }, [id, name, version]);
  return nodes;
}

/** The folder rows under the album's own row: nested, each opened and closed with its arrow. */
export function FolderTreeRows(props: {
  nodes: FolderNode[];
  indent: number;
  chosen: string | null;
  onChoose: (node: FolderNode) => void;
}) {
  const { nodes, indent, chosen, onChoose } = props;
  const [closed, setClosed] = useState<Set<string>>(new Set());
  const rows: FolderNode[] = [];
  let hiddenBelow: number | null = null;
  for (const n of nodes) {
    if (hiddenBelow !== null && n.depth > hiddenBelow) continue;
    hiddenBelow = null;
    rows.push(n);
    if (closed.has(n.key)) hiddenBelow = n.depth;
  }
  const toggle = (key: string) =>
    setClosed((old) => {
      const next = new Set(old);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  return (
    <ul className="al-folders" role="tree" aria-label="Folders">
      {rows.map((n) => {
        const open = !closed.has(n.key);
        const on = chosen === n.key;
        return (
          <li key={n.key} role="treeitem" aria-expanded={n.hasChildren ? open : undefined} aria-selected={on} className="al-folder-row" style={{ paddingLeft: indent + (n.depth - 1) * 20 }}>
            {n.hasChildren ? (
              <button className="al-folder-arrow" aria-label={`${open ? "Close" : "Open"} ${n.path.join(" › ")}`} onClick={() => toggle(n.key)}>
                {open ? <ChevronDown size={16} aria-hidden="true" /> : <ChevronRight size={16} aria-hidden="true" />}
              </button>
            ) : (
              <span className="al-folder-arrow" aria-hidden="true" />
            )}
            <button className={`al-folder${on ? " on" : ""}`} aria-current={on} title={n.path.join(" › ")} onClick={() => onChoose(n)}>
              {on ? <FolderOpen size={16} aria-hidden="true" /> : <Folder size={16} aria-hidden="true" />}
              <span className="al-folder-name">{n.name}</span>
              <span className="al-li-count">{n.count.toLocaleString()}</span>
            </button>
          </li>
        );
      })}
    </ul>
  );
}
