/**
 * Inside a folder-tree album (CC-067): two views, switched with a big two-way switch at the top.
 * - Folders (the default), like a file manager: the path to click back up any level ("Old Bower Pictures ›
 *   1957 › (07) July"), this folder's folders as big tiles (name, count, a small cover; click to go in,
 *   drop photos on one to move them there), then the photos directly in this folder.
 * - List: the long list of photos with a bold heading per folder.
 * The album remembers its view. Moving, New folder here, Rename folder and Remove empty folder change the
 * album only (albums.set_album_folder and the others); where a photo was found at import never changes.
 */
import { undoTreeChange } from "./albumUndo";
import { ChevronRight, Folder, FolderInput, FolderPlus, FolderTree as TreeIcon, List, Pencil, Trash2 } from "lucide-react";
import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import { call } from "../api/client";
import { Thumb } from "../components/Thumb";
import { makeFilter } from "../api/filters";
import type { AlbumDetail, AlbumFolder, PhotoSummary } from "../api/types";
import { Modal } from "../components/Dialogs";
import { keepChoice, readChoice } from "../state/choices";
import { useNotices } from "../state/notices";
import { useFitOnScreen } from "../components/useFitOnScreen";
import { carriesPhotos, draggedPhotos, folderWords, subFolders, useAlbumFolders } from "./FolderTree";
import { photoWords } from "./tree";
import { PickTree, useOpenLines, type PickNode } from "./PickTree";
import { folderPutWords } from "./putIn";
import { reasonsWords } from "../state/failureWords";

export type FolderViewKind = "folders" | "list";

const VIEW_KEY = (albumId: number) => `pyphoto.albumFolderView.${albumId}`;

export function readFolderView(albumId: number): FolderViewKind {
  return readChoice(VIEW_KEY(albumId)) === "list" ? "list" : "folders";
}

/** Everything a folder-tree album's view needs: its folders, where you are, the view, and the changes. */
export function useFolderAlbum({ detail, active, refreshToken, onMoved }: {
  detail: AlbumDetail | null;
  /** The album is open (not a new album, not converting). */
  active: boolean;
  refreshToken: number;
  /** After photos moved or folders changed: the grid and the counts load again. */
  onMoved: () => void;
}) {
  const { notify, fail } = useNotices();
  const isTree = active && !!detail?.is_folder_tree && detail.membership === "filter";
  const albumId = isTree ? detail!.album_id : null;
  const name = detail?.name ?? "";
  const [version, setVersion] = useState(0);
  const folders = useAlbumFolders(albumId, `${version}.${refreshToken}`);
  const [folder, setFolderState] = useState("");
  const [view, setViewState] = useState<FolderViewKind>("folders");
  const [menu, setMenu] = useState<{ folder: string; x: number; y: number } | null>(null);
  const [dialog, setDialog] = useState<{ kind: "new"; parent: string } | { kind: "rename"; folder: string } | { kind: "move"; ids: number[] } | null>(null);

  useEffect(() => {
    if (albumId !== null) setViewState(readFolderView(albumId));
  }, [albumId]);
  const setView = useCallback(
    (v: FolderViewKind) => {
      setViewState(v);
      if (albumId !== null) keepChoice(VIEW_KEY(albumId), v);
    },
    [albumId],
  );
  // A folder that is gone (renamed, removed, or another album opened) goes back to the top.
  useEffect(() => {
    if (folders && folder && !folders.some((f) => f.folder.toLocaleLowerCase() === folder.toLocaleLowerCase())) setFolderState("");
  }, [folders, folder]);

  const changed = useCallback(() => {
    setVersion((v) => v + 1);
    onMoved();
  }, [onMoved]);
  const undo = useCallback(() => undoTreeChange(albumId ?? 0)().then(changed), [changed, albumId]);

  const move = useCallback(
    async (ids: number[], to: string) => {
      if (albumId === null) return;
      if (!ids.length) return notify("Choose photos first: click one, or Ctrl+A for all. Then drag them onto a folder, or right-click › Move to album folder….");
      try {
        const r = await call("albums/set_album_folder", { album_id: albumId, photo_ids: ids, folder: to });
        const where = to ? r.name : name;
        if (!r.changed && !r.failed.length) return notify(`${ids.length === 1 ? "That photo is" : "Those photos are"} in ${where} already.`);
        if (!r.changed) return notify(`Those photos could not be put in ${where}: ${reasonsWords(r.failed)}`, "warn");
        notify(
          `${folderPutWords(r, where)}${r.failed.length ? ` ${photoWords(r.failed.length)} could not be put there: ${reasonsWords(r.failed)}` : ""}`,
          r.failed.length ? "warn" : "done",
          r.changed ? { label: "Undo", run: undo } : undefined,
        );
        changed();
      } catch (e) {
        fail(e, "Move to album folder");
      }
    },
    [albumId, name, notify, fail, undo, changed],
  );

  const makeFolder = async (parent: string, folderName: string) => {
    if (albumId === null) return;
    try {
      const f = await call("albums/create_album_folder", { album_id: albumId, parent, name: folderName });
      notify(`Made the folder ${folderWords(name, f.folder)}. Drag photos onto it to move them in.`, "done", { label: "Undo", run: undo });
      setDialog(null);
      changed();
    } catch (e) {
      fail(e, "New folder");
    }
  };
  const renameFolder = async (old: string, folderName: string) => {
    if (albumId === null) return;
    try {
      const f = await call("albums/update_album_folder", { album_id: albumId, folder: old, name: folderName });
      notify(`Renamed the folder to ${f.name}. Its photos' tags follow.`, "done", { label: "Undo", run: undo });
      if (folder.toLocaleLowerCase() === old.toLocaleLowerCase()) setFolderState(f.folder);
      setDialog(null);
      changed();
    } catch (e) {
      fail(e, "Rename folder");
    }
  };
  const removeFolder = async (gone: string) => {
    if (albumId === null) return;
    const f = folders?.find((x) => x.folder === gone);
    if (!gone) return notify(`The top folder is the album itself; it can't be removed.`);
    if (f && f.total_count > 0)
      return notify(`${f.name} still holds ${photoWords(f.total_count)}. Move them to another folder first, then remove it.`, "warn");
    try {
      await call("albums/delete_album_folder", { album_id: albumId, folder: gone });
      notify(`Removed the empty folder ${f?.name ?? gone}.`, "done", { label: "Undo", run: undo });
      changed();
    } catch (e) {
      fail(e, "Remove empty folder");
    }
  };

  const overlays: ReactNode = isTree ? (
    <>
      {menu && (
        <FolderMenu
          x={menu.x}
          y={menu.y}
          top={!menu.folder}
          onClose={() => setMenu(null)}
          onOpen={() => {
            setFolderState(menu.folder);
            setMenu(null);
          }}
          onNew={() => {
            setDialog({ kind: "new", parent: menu.folder });
            setMenu(null);
          }}
          onRename={() => {
            if (!menu.folder) notify("The top folder is named by the album: rename the album on the right instead.");
            else setDialog({ kind: "rename", folder: menu.folder });
            setMenu(null);
          }}
          onRemove={() => {
            void removeFolder(menu.folder);
            setMenu(null);
          }}
        />
      )}
      {dialog?.kind === "new" && (
        <NameDialog
          title="New folder"
          words={`A new empty folder inside ${folderWords(name, dialog.parent)}.`}
          start=""
          action="Make folder"
          onClose={() => setDialog(null)}
          onDone={(n) => void makeFolder(dialog.parent, n)}
        />
      )}
      {dialog?.kind === "rename" && (
        <NameDialog
          title="Rename folder"
          words={`A new name for ${folderWords(name, dialog.folder)}. Its photos move with it; where they came from is kept.`}
          start={dialog.folder.split("/").pop() ?? ""}
          action="Rename"
          onClose={() => setDialog(null)}
          onDone={(n) => void renameFolder(dialog.folder, n)}
        />
      )}
      {dialog?.kind === "move" && folders && (
        <MovePicker
          albumName={name}
          folders={folders}
          count={dialog.ids.length}
          start={folder}
          onClose={() => setDialog(null)}
          onMove={(to) => {
            const ids = dialog.ids;
            setDialog(null);
            void move(ids, to);
          }}
        />
      )}
    </>
  ) : null;

  return {
    isTree,
    albumId,
    folders: isTree ? folders : null,
    folder: isTree ? folder : "",
    setFolder: setFolderState,
    view: isTree ? view : ("list" as FolderViewKind),
    setView,
    move,
    /** Right-click › Move to album folder…: the tree picker. */
    askMove: (ids: number[]) =>
      ids.length ? setDialog({ kind: "move", ids }) : notify("Choose photos first: click one, or Ctrl+A for all. Then Move to album folder… puts them in another folder of this album."),
    askNewFolder: (parent: string) => setDialog({ kind: "new", parent }),
    openMenu: (f: string, x: number, y: number) => setMenu({ folder: f, x, y }),
    overlays,
  };
}

export type FolderAlbum = ReturnType<typeof useFolderAlbum>;

/** The big two-way switch: Folders or List. */
export function ViewSwitch({ view, onView }: { view: FolderViewKind; onView: (v: FolderViewKind) => void }) {
  return (
    <div className="al-viewswitch" role="group" aria-label="Show this album as">
      <button className={view === "folders" ? "on" : ""} aria-pressed={view === "folders"} onClick={() => onView("folders")}>
        <TreeIcon size={18} aria-hidden="true" /> Folders
      </button>
      <button className={view === "list" ? "on" : ""} aria-pressed={view === "list"} onClick={() => onView("list")}>
        <List size={18} aria-hidden="true" /> List
      </button>
    </div>
  );
}

/** The path back up: every level is a button. */
export function FolderPath({ albumName, folder, onGo, onDropPhotos }: { albumName: string; folder: string; onGo: (f: string) => void; onDropPhotos: (f: string, ids: number[]) => void }) {
  const parts = folder.split("/").filter(Boolean);
  const steps = [{ name: albumName, at: "" }, ...parts.map((p, i) => ({ name: p, at: parts.slice(0, i + 1).join("/") }))];
  return (
    <nav className="al-path" aria-label="Where you are in the album">
      {steps.map((s, i) => (
        <span key={s.at} className="al-path-step">
          {i > 0 && <ChevronRight size={16} aria-hidden="true" />}
          <button
            className={i === steps.length - 1 ? "on" : ""}
            aria-current={i === steps.length - 1 ? "location" : undefined}
            onClick={() => onGo(s.at)}
            onDragOver={(e) => carriesPhotos(e) && e.preventDefault()}
            onDrop={(e) => {
              e.preventDefault();
              const ids = draggedPhotos(e);
              if (ids?.length) onDropPhotos(s.at, ids);
            }}
          >
            {s.name}
          </button>
        </span>
      ))}
    </nav>
  );
}

/** The covers of some folders, one engine call for all of them. */
function useFolderCovers(folders: AlbumFolder[]): Map<number, PhotoSummary> {
  const [covers, setCovers] = useState<Map<number, PhotoSummary>>(new Map());
  const ids = folders.map((f) => f.cover_photo_id).filter((x): x is number => x !== null);
  const key = ids.join(",");
  useEffect(() => {
    if (!ids.length) return;
    let live = true;
    call("filters/list_photos", { filter: { ...makeFilter([{ type: "rule", kind: "photo_ids", photo_ids: ids }]), include_in_review: true }, page_size: ids.length })
      .then((p) => live && setCovers(new Map(p.items.map((s) => [s.photo_id, s]))))
      .catch(() => undefined);
    return () => {
      live = false;
    };
    // the key says when the covers changed
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  return covers;
}

/** This folder's folders as big tiles, and New folder here. */
export function FolderTiles({ albumName, folders, folder, onGo, onDropPhotos, onMenu, onNewFolder }: {
  albumName: string;
  folders: AlbumFolder[];
  folder: string;
  onGo: (f: string) => void;
  onDropPhotos: (f: string, ids: number[]) => void;
  onMenu: (f: string, x: number, y: number) => void;
  onNewFolder: (parent: string) => void;
}) {
  const kids = useMemo(() => subFolders(folders, folder), [folders, folder]);
  const covers = useFolderCovers(kids);
  const [dropOn, setDropOn] = useState<string | null>(null);
  const here = folders.find((f) => f.folder.toLocaleLowerCase() === folder.toLocaleLowerCase());
  return (
    <section className="al-tiles-wrap" aria-label={`Folders in ${folderWords(albumName, folder)}`}>
      <ul className="al-tiles">
        {kids.map((f) => {
          const cover = f.cover_photo_id !== null ? covers.get(f.cover_photo_id) : undefined;
          return (
            <li key={f.folder}>
              <button
                className={`al-tile${dropOn === f.folder ? " drop" : ""}`}
                title={`Open ${f.name}. Drag photos here to move them into it; right-click for more.`}
                onClick={() => onGo(f.folder)}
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
                <span className="al-tile-cover">
                  {cover ? <Thumb photo={cover} size="small" boxClass="al-tile-thumb" loading="lazy" /> : <Folder size={40} aria-hidden="true" />}
                  <span className="al-tile-badge" aria-hidden="true">
                    <Folder size={14} />
                  </span>
                </span>
                <span className="al-tile-name">{f.name}</span>
                <span className="al-tile-count">{f.total_count ? photoWords(f.total_count) : "Empty"}</span>
              </button>
            </li>
          );
        })}
        <li>
          <button className="al-tile al-tile-new" onClick={() => onNewFolder(folder)}>
            <span className="al-tile-cover">
              <FolderPlus size={36} aria-hidden="true" />
            </span>
            <span className="al-tile-name">New folder here…</span>
            <span className="al-tile-count">An empty folder to move photos into</span>
          </button>
        </li>
      </ul>
      <h3 className="al-here">
        {here && here.photo_count > 0
          ? `${photoWords(here.photo_count)} directly in ${here.name}`
          : kids.length
            ? `No photos directly in ${here?.name ?? albumName}: open a folder above.`
            : `${here?.name ?? albumName} is empty. Drag photos onto it in the tree on the left to move them here.`}
      </h3>
    </section>
  );
}

function FolderMenu({ x, y, top, onClose, onOpen, onNew, onRename, onRemove }: { x: number; y: number; top: boolean; onClose: () => void; onOpen: () => void; onNew: () => void; onRename: () => void; onRemove: () => void }) {
  const fit = useFitOnScreen<HTMLDivElement>(x, y);
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        onClose();
      }
    };
    window.addEventListener("keydown", key, true);
    return () => window.removeEventListener("keydown", key, true);
  }, [onClose]);
  return (
    <div className="al-pop-back" onMouseDown={(e) => e.target === e.currentTarget && onClose()} onContextMenu={(e) => e.preventDefault()}>
      <div className="popover al-folder-menu" role="menu" aria-label="Folder" ref={fit.ref} style={fit.style}>
        <button className="menu-item" role="menuitem" onClick={onOpen}>
          <Folder size={15} aria-hidden="true" /> Open
        </button>
        <button className="menu-item" role="menuitem" onClick={onNew}>
          <FolderPlus size={15} aria-hidden="true" /> New folder here…
        </button>
        {!top && (
          <button className="menu-item" role="menuitem" onClick={onRename}>
            <Pencil size={15} aria-hidden="true" /> Rename folder…
          </button>
        )}
        {!top && (
          <button className="menu-item" role="menuitem" onClick={onRemove}>
            <Trash2 size={15} aria-hidden="true" /> Remove empty folder
          </button>
        )}
      </div>
    </div>
  );
}

function NameDialog({ title, words, start, action, onClose, onDone }: { title: string; words: string; start: string; action: string; onClose: () => void; onDone: (name: string) => void }) {
  const [text, setText] = useState(start);
  const { notify } = useNotices();
  const done = () => {
    const n = text.trim();
    if (!n) return notify("Type a name for the folder first.");
    if (/[/\\|]/.test(n)) return notify("A folder name can't hold / \\ or |. Use another sign, such as a dash.", "warn");
    onDone(n);
  };
  return (
    <Modal
      title={title}
      onClose={onClose}
      className="al-name-dialog"
      foot={
        <>
          <button className="btn ghost" onClick={onClose}>
            Cancel
          </button>
          <button className="btn primary" onClick={done}>
            {action}
          </button>
        </>
      }
    >
      <p>{words}</p>
      <label className="al-name-field">
        Folder name
        <input
          autoFocus
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") done();
          }}
        />
      </label>
    </Modal>
  );
}

/** Move to album folder…: the album's tree as the left panel shows it (PickTree), closed at first: the album
 * and its top folders, each opened with its arrow. Pick a folder and Move here (or double-click it). */
export function MovePicker({ albumName, folders, count, start, onClose, onMove }: { albumName: string; folders: AlbumFolder[]; count: number; start: string; onClose: () => void; onMove: (folder: string) => void }) {
  const { notify } = useNotices();
  const [picked, setPicked] = useState<string | null>(null);
  const TOP = "\u0000top";
  const { opened, toggle } = useOpenLines([TOP]);
  const nodes = useMemo<PickNode[]>(
    () =>
      folders.map((f) => {
        const here = f.folder.toLocaleLowerCase() === start.toLocaleLowerCase();
        return {
          key: f.depth === 0 ? TOP : f.folder,
          depth: f.depth,
          label: f.depth === 0 ? albumName : f.name,
          hasChildren: f.depth === 0 ? folders.length > 1 : f.has_children,
          icon: <Folder size={18} aria-hidden="true" />,
          after: here ? <span className="muted small">(you are here)</span> : undefined,
          note: f.total_count.toLocaleString(),
        };
      }),
    [folders, albumName, start, TOP],
  );
  const folderOf = (key: string) => (key === TOP ? (folders.find((f) => f.depth === 0)?.folder ?? "") : key);
  return (
    <Modal
      title="Move to album folder"
      onClose={onClose}
      className="al-move-dialog"
      foot={
        <>
          <button className="btn ghost" onClick={onClose}>
            Cancel
          </button>
          <button className="btn primary" onClick={() => (picked === null ? notify("Click the folder to move them to first.") : onMove(folderOf(picked)))}>
            <FolderInput size={15} aria-hidden="true" /> Move here
          </button>
        </>
      }
    >
      <p>
        Move {photoWords(count)} to another folder of the album <strong>{albumName}</strong>. Only this album changes: where the photos came from is kept, and
        their tags follow the folder. Open a folder with its arrow to see the folders inside it.
      </p>
      <div className="al-move-tree">
        <PickTree nodes={nodes} label="Folders to move to" picked={picked} opened={opened} onToggle={toggle} onPick={setPicked} onConfirm={(k) => onMove(folderOf(k))} />
      </div>
    </Modal>
  );
}
