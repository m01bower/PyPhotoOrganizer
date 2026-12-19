/**
 * A folder-tree album's own folders (Spec 3, Imported folder trees; CC-064, CC-067), as a true tree at every
 * depth: "Old Bower Pictures › 1957 › (07) July", each folder by its own name with its count, opened and
 * closed with its arrow. The engine gives the folders (albums.list_album_folders): a photo's folder is
 * where Move to folder put it in this album, else where its original folder sits. Photos dragged onto a
 * folder move there (in this album only); right-click a folder for New folder here, Rename and Remove.
 * The same rows serve the Albums tab's album list; the Photos sidebar has its own lines (Sidebar.tsx).
 */
import { ChevronDown, ChevronRight, Folder, FolderOpen } from "lucide-react";
import { useEffect, useMemo, useState, type DragEvent, type MouseEvent } from "react";
import { call } from "../api/client";
import { FILTER_VERSION } from "../api/filters";
import type { AlbumFolder, Filter, FilterRule } from "../api/types";
import { targetIds, type Selection } from "../state/selection";

/** Drag data: photos being put into an album or moved to a folder. */
export const DRAG_PHOTOS = "application/x-pyphoto-photos";

/** The album's folders, loaded again when version changes; null while loading or for another kind of album. */
export function useAlbumFolders(albumId: number | null, version: number | string): AlbumFolder[] | null {
  const [folders, setFolders] = useState<AlbumFolder[] | null>(null);
  useEffect(() => {
    if (albumId === null) {
      setFolders(null);
      return;
    }
    let live = true;
    call("albums/list_album_folders", { album_id: albumId })
      .then((f) => live && setFolders(f))
      .catch(() => live && setFolders([]));
    return () => {
      live = false;
    };
  }, [albumId, version]);
  return folders;
}

/** The rule for one folder of the album: its own photos, or with those of every folder inside it. */
export function folderRule(albumId: number, folder: string, below: boolean): FilterRule {
  return { type: "rule", kind: "album_folder", album_ids: [albumId], folder, include_below: below };
}

/** The album's photos in one folder, or in it and below it: exactly what the folder's counts count (CC-069).
 * The folder rule holds only the album's own photos (its rules' photos and those put in its folders by hand),
 * photos still in review too when the album's rules show those; so the album's rules are not repeated here. */
export function albumFolderFilter(_base: Filter, albumId: number, folder: string, below: boolean): Filter {
  return {
    version: FILTER_VERSION,
    include_in_review: true,
    root: { type: "group", negate: false, items: [{ join: "and", node: folderRule(albumId, folder, below) }] },
  } as Filter;
}

/** "Old Bower Pictures › 1957 › (07) July". */
export function folderWords(albumName: string, folder: string): string {
  return [albumName, ...folder.split("/").filter(Boolean)].join(" › ");
}

/** The folders directly inside one folder. */
export function subFolders(folders: AlbumFolder[], folder: string): AlbumFolder[] {
  const depth = folder ? folder.split("/").length : 0;
  const low = folder.toLocaleLowerCase();
  return folders.filter((f) => f.depth === depth + 1 && (!folder || f.folder.toLocaleLowerCase().startsWith(low + "/")));
}

/** Photos dragged from a grid: the ones being dragged, or none. */
export function draggedPhotos(e: DragEvent): number[] | null {
  const raw = e.dataTransfer.getData(DRAG_PHOTOS);
  if (!raw) return null;
  try {
    const ids = JSON.parse(raw) as unknown;
    return Array.isArray(ids) ? ids.filter((x): x is number => typeof x === "number") : null;
  } catch {
    return null;
  }
}

export const carriesPhotos = (e: DragEvent) => [...e.dataTransfer.types].includes(DRAG_PHOTOS);

/**
 * A grid's photos as a drag source: the photo pressed, or every chosen photo when it is one of them.
 * Spread on the element around the grid; the cells themselves are draggable (PhotoGrid draggablePhotos), so
 * the browser drags the photo under the pointer. CC-073: the grid area itself was draggable, which dragged a
 * picture of the whole screen in the Photos tab; it never is now. Several photos show as "N photos".
 */
export function photoDragProps(selection: Selection, pressed: { current: number | null }) {
  return {
    onMouseDown: (e: MouseEvent) => {
      const cell = (e.target as HTMLElement).closest("[data-photo-id]");
      pressed.current = cell ? Number(cell.getAttribute("data-photo-id")) : null;
    },
    onDragStart: (e: DragEvent) => {
      const cell = (e.target as HTMLElement).closest?.("[data-photo-id]");
      const id = cell ? Number(cell.getAttribute("data-photo-id")) : pressed.current;
      if (id === null || !cell) return e.preventDefault();
      const ids = selection.ids.has(id) ? targetIds(selection) : [id];
      e.dataTransfer.setData(DRAG_PHOTOS, JSON.stringify(ids));
      e.dataTransfer.effectAllowed = "copyMove";
      if (ids.length > 1) dragBadge(e, `${ids.length.toLocaleString()} photos`);
    },
  };
}

/** The picture under the pointer while several photos are dragged: a badge that says how many. */
function dragBadge(e: DragEvent, words: string): void {
  if (typeof document === "undefined" || !e.dataTransfer.setDragImage) return;
  const badge = document.createElement("div");
  badge.className = "drag-badge";
  badge.textContent = words;
  document.body.appendChild(badge);
  e.dataTransfer.setDragImage(badge, 12, 12);
  setTimeout(() => badge.remove(), 0);
}

/** The folder rows under the album's own row: nested at every depth, each opened and closed with its arrow. */
export function FolderTreeRows(props: {
  folders: AlbumFolder[];
  albumName: string;
  indent: number;
  chosen: string | null;
  onChoose: (folder: string) => void;
  onDropPhotos: (folder: string, ids: number[]) => void;
  onMenu: (folder: string, x: number, y: number) => void;
}) {
  const { folders, albumName, indent, chosen, onChoose, onDropPhotos, onMenu } = props;
  const [closed, setClosed] = useState<Set<string>>(new Set());
  const [dropOn, setDropOn] = useState<string | null>(null);
  const rows = useMemo(() => {
    const out: AlbumFolder[] = [];
    let hiddenBelow: number | null = null;
    for (const f of folders) {
      if (f.depth === 0) continue;
      if (hiddenBelow !== null && f.depth > hiddenBelow) continue;
      hiddenBelow = null;
      out.push(f);
      if (closed.has(f.folder)) hiddenBelow = f.depth;
    }
    return out;
  }, [folders, closed]);
  const toggle = (key: string) =>
    setClosed((old) => {
      const next = new Set(old);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  if (!rows.length) return null;
  return (
    <ul className="al-folders" role="tree" aria-label={`Folders of ${albumName}`}>
      {rows.map((f) => {
        const open = !closed.has(f.folder);
        const on = chosen !== null && chosen.toLocaleLowerCase() === f.folder.toLocaleLowerCase();
        const words = folderWords(albumName, f.folder);
        return (
          <li
            key={f.folder}
            role="treeitem"
            aria-level={f.depth}
            aria-expanded={f.has_children ? open : undefined}
            aria-selected={on}
            className="al-folder-row"
            style={{ paddingLeft: indent + (f.depth - 1) * 20 }}
          >
            {f.has_children ? (
              <button className="al-folder-arrow" aria-label={`${open ? "Close" : "Open"} ${f.path.join(" › ")}`} onClick={() => toggle(f.folder)}>
                {open ? <ChevronDown size={18} aria-hidden="true" /> : <ChevronRight size={18} aria-hidden="true" />}
              </button>
            ) : (
              <span className="al-folder-arrow" aria-hidden="true" />
            )}
            <button
              className={`al-folder${on ? " on" : ""}${dropOn === f.folder ? " drop" : ""}`}
              aria-current={on}
              title={`${words}. Drag photos here to move them into this folder; right-click for more.`}
              onClick={() => onChoose(f.folder)}
              onContextMenu={(e) => {
                e.preventDefault();
                onMenu(f.folder, e.clientX, e.clientY);
              }}
              onDragOver={(e) => {
                if (!carriesPhotos(e)) return;
                e.preventDefault();
                setDropOn(f.folder);
              }}
              onDragLeave={() => setDropOn((d) => (d === f.folder ? null : d))}
              onDrop={(e) => {
                e.preventDefault();
                setDropOn(null);
                const ids = draggedPhotos(e);
                if (ids?.length) onDropPhotos(f.folder, ids);
              }}
            >
              {on ? <FolderOpen size={16} aria-hidden="true" /> : <Folder size={16} aria-hidden="true" />}
              <span className="al-folder-name">{f.name}</span>
              <span className="al-li-count">{f.total_count.toLocaleString()}</span>
            </button>
          </li>
        );
      })}
    </ul>
  );
}
