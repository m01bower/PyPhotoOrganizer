/**
 * Add to album (key A, Actions › Add to album…, right-click › Add to album…; Spec 7, Saved filters and Add
 * to album; board AddToAlbum; CC-069): every album, both kinds, as the album tree, recent albums first.
 * - A hand-picked album takes the photos (Undo takes out only the ones that were not in before).
 * - A folder-tree album opens with its arrow to its folders, at every depth: pick the album (its top folder)
 *   or a folder. The photos go into that folder as files into a folder: they get the album and the
 *   folder's tags; the original files never move.
 * - A smart album whose rules look for tags: the photos get those tags (the footer names them).
 * - A smart album whose rules can't be met that way (dates, places, folders…) is listed with the reason,
 *   and can't be chosen. + New album makes a hand-picked album inside the one chosen.
 */
import { ChevronDown, ChevronRight, Folder, FolderOpen, Lock, Plus, Search } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { call } from "../api/client";
import type { AlbumDetail, AlbumTarget } from "../api/types";
import { useNotices } from "../state/notices";
import { AlbumIcon } from "./icons";
import { NewAlbumDialog } from "./NewAlbumDialog";
import { photoWords } from "./tree";
import { CloseButton } from "../components/CloseButton";
import { useAlbumFolders } from "./FolderTree";
import { placeWords, putInAlbum, tagWords } from "./putIn";

/** Up to this many photos, every album row says how many of them it holds ("All 3 in", "1 of 3 in"). */
const MAX_ROWS_CHECK = 100;

interface Picked {
  target: AlbumTarget;
  /** A folder of a folder-tree album ("" its top); null for other albums. */
  folder: string | null;
}

export function AddToAlbum({ ids, onDone, onClose }: { ids: number[]; onDone: () => void; onClose: () => void }) {
  const { notify, fail } = useNotices();
  const [targets, setTargets] = useState<AlbumTarget[] | null>(null);
  const [recent, setRecent] = useState<number[]>([]);
  const [text, setText] = useState("");
  const [picked, setPicked] = useState<Picked | null>(null);
  const [opened, setOpened] = useState<Set<number>>(new Set());
  const [making, setMaking] = useState<{ parent: number | null } | null>(null);
  const [token, setToken] = useState(0);
  const [held, setHeld] = useState<Map<number, number>>(new Map());
  const [busy, setBusy] = useState(false);

  // How many of the photos each album holds already, for every row.
  useEffect(() => {
    let live = true;
    if (ids.length > MAX_ROWS_CHECK) return;
    Promise.all(ids.map((id) => call("albums/list_photo_albums", { photo_id: id }).catch(() => [])))
      .then((all) => {
        const m = new Map<number, number>();
        for (const list of all) for (const a of list) m.set(a.album_id, (m.get(a.album_id) ?? 0) + 1);
        if (live) setHeld(m);
      })
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [ids, token]);

  // Esc closes the picker.
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !making) {
        e.stopPropagation();
        onClose();
      }
    };
    window.addEventListener("keydown", key, true);
    return () => window.removeEventListener("keydown", key, true);
  }, [onClose, making]);

  useEffect(() => {
    call("albums/list_album_targets", {})
      .then(setTargets)
      .catch((e) => {
        fail(e, "Albums");
        setTargets([]);
      });
    call("albums/list_recent_albums", { page_size: 5 })
      .then((p) => setRecent(p.items.map((a) => a.album_id)))
      .catch(() => setRecent([]));
  }, [fail, token]);

  const byId = useMemo(() => new Map((targets ?? []).map((t) => [t.album_id, t])), [targets]);
  const found = useMemo(() => {
    const words = text.trim().toLocaleLowerCase();
    if (!words || !targets) return null;
    return targets.filter((t) => t.path.join(" ").toLocaleLowerCase().includes(words));
  }, [text, targets]);
  const recentRows = recent.map((id) => byId.get(id)).filter((t): t is AlbumTarget => !!t && t.add_by !== "none");

  const choose = (target: AlbumTarget, folder: string | null) => {
    if (target.add_by === "none") {
      setPicked(null);
      notify(`${target.name} can't take photos: ${target.reason ?? "its rules decide what it holds."}`, "info");
      return;
    }
    setPicked({ target, folder: target.add_by === "folder" ? (folder ?? "") : null });
  };

  const add = async () => {
    if (!picked) {
      notify("Choose an album first: click one in the list, or find it by name.");
      return;
    }
    if (busy) return;
    setBusy(true);
    const ok = await putInAlbum(picked.target, picked.folder, ids, notify, fail, onDone);
    setBusy(false);
    if (ok) onClose();
  };

  const toggle = (id: number) =>
    setOpened((s) => {
      const n = new Set(s);
      if (n.has(id)) n.delete(id);
      else n.add(id);
      return n;
    });

  const row = (t: AlbumTarget, key: string, depth: number, label = t.name) => {
    const on = picked?.target.album_id === t.album_id && (picked.folder === null || picked.folder === "");
    const n = held.get(t.album_id) ?? 0;
    const inWords = n ? (n === ids.length ? `All ${ids.length} in` : `${n} of ${ids.length} in`) : "";
    const tree = t.add_by === "folder";
    const open = opened.has(t.album_id);
    return (
      <li key={key}>
        <div className="al-pick-line" style={{ paddingLeft: depth * 16 }}>
          {tree ? (
            <button className="al-pick-arrow" aria-label={`${open ? "Close" : "Open"} the folders of ${t.name}`} aria-expanded={open} onClick={() => toggle(t.album_id)}>
              {open ? <ChevronDown size={16} aria-hidden="true" /> : <ChevronRight size={16} aria-hidden="true" />}
            </button>
          ) : (
            <span className="al-pick-arrow" aria-hidden="true" />
          )}
          <button className={`al-pick${on ? " on" : ""}${t.add_by === "none" ? " cannot" : ""}`} aria-pressed={on} title={t.reason ?? undefined} onClick={() => choose(t, tree ? "" : null)}>
            <AlbumIcon membership={t.membership} />
            <span className="al-pick-name">{label}</span>
            {t.is_protected && <Lock size={11} className="al-mark" aria-label="Protected" />}
            {t.add_by === "none" ? (
              <span className="small muted">Can't take photos</span>
            ) : (
              <span className={`small ${inWords.startsWith("All") ? "al-green" : "muted"}`}>{inWords}</span>
            )}
          </button>
        </div>
        {tree && open && <FolderRows target={t} depth={depth + 1} picked={picked} onPick={(f) => choose(t, f)} />}
      </li>
    );
  };

  if (making) {
    return (
      <NewAlbumDialog
        parentId={making.parent}
        onClose={() => setMaking(null)}
        onMade={(a: AlbumDetail) => {
          setToken((t) => t + 1);
          setPicked({
            target: { album_id: a.album_id, name: a.name, parent_id: a.parent_id, path: a.path, depth: a.path.length - 1, membership: a.membership, is_folder_tree: false, is_protected: a.is_protected, add_by: "photos", tags: [], reason: null },
            folder: null,
          });
        }}
      />
    );
  }

  const where = picked ? placeWords(picked.target, picked.folder) : "";
  const button = !picked ? "Choose an album" : picked.target.add_by === "folder" ? `Put ${photoWords(ids.length)} in ${where}` : `Add ${photoWords(ids.length)} to ${picked.target.name}`;
  const words = ids.length === 1 ? "1 photo" : `${ids.length.toLocaleString()} photos`;
  const list = found ?? targets ?? [];
  return (
    <div className="al-pop-back" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="al-pop" role="dialog" aria-label={`Add ${words} to an album`} aria-modal="true">
        <div className="al-pop-head">
          <strong>Add {words} selected to an album</strong>
          <span className="spacer" />
          <CloseButton onClose={onClose} />
        </div>
        <label className="al-search al-pop-find">
          <Search size={14} aria-hidden="true" />
          <input className="input" autoFocus aria-label="Find an album" placeholder="Find an album" value={text} onChange={(e) => setText(e.target.value)} />
        </label>
        <div className="al-pop-list">
          {!found && recentRows.length > 0 && (
            <>
              <div className="al-label">Recent</div>
              <ul className="al-picks al-recent" aria-label="Recent albums">
                {recentRows.map((t) => row(t, `r${t.album_id}`, 0, t.path.join(" › ")))}
              </ul>
            </>
          )}
          {targets === null ? (
            <p className="muted al-pad">Loading…</p>
          ) : !list.length ? (
            <p className="muted al-pad">{found ? "No album has that name." : "No albums yet. + New album makes one."}</p>
          ) : (
            <ul className="al-picks" aria-label="Albums">
              {list.map((t) => row(t, `a${t.album_id}`, found ? 0 : t.depth, found ? t.path.join(" › ") : t.name))}
            </ul>
          )}
        </div>
        <div className="al-pop-foot">
          {picked && <p className="muted small">{footWords(picked, where)}</p>}
          <div className="al-row-gap">
            <button className="link al-add" onClick={() => setMaking({ parent: picked && picked.target.membership === "hand_picked" ? picked.target.album_id : null })}>
              <Plus size={13} /> New album
            </button>
            <span className="spacer" />
            <button className="btn ghost" onClick={onClose}>
              Cancel
            </button>
            <button className="btn primary" onClick={() => void add()}>
              {button}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}

function footWords(p: Picked, where: string): string {
  const t = p.target;
  if (t.add_by === "folder") return `They go in ${where} and get that folder's tags, like the photos that came from there. The original files stay where they are.`;
  if (t.add_by === "tags") return `${t.name} picks photos by their tags: these photos get the tag ${tagWords(t.tags)}.`;
  return `Writes the tag Albums › ${t.path.join(" › ")}`;
}

/** A folder-tree album's folders, nested at every depth, each one a place to put the photos. */
function FolderRows({ target, depth, picked, onPick }: { target: AlbumTarget; depth: number; picked: Picked | null; onPick: (folder: string) => void }) {
  const folders = useAlbumFolders(target.album_id, 0);
  if (!folders) return <p className="muted small al-pad">Loading folders…</p>;
  const rows = folders.filter((f) => f.depth > 0);
  if (!rows.length) return <p className="muted small al-pad">No folders inside {target.name}: the photos go in its top folder.</p>;
  return (
    <ul className="al-picks al-pick-folders" role="group" aria-label={`Folders of ${target.name}`}>
      {rows.map((f) => {
        const on = picked?.target.album_id === target.album_id && picked.folder?.toLocaleLowerCase() === f.folder.toLocaleLowerCase();
        return (
          <li key={f.folder}>
            <button className={`al-pick${on ? " on" : ""}`} style={{ paddingLeft: 10 + (depth + f.depth - 1) * 16 + 22 }} aria-pressed={on} onClick={() => onPick(f.folder)}>
              {on ? <FolderOpen size={15} aria-hidden="true" /> : <Folder size={15} aria-hidden="true" />}
              <span className="al-pick-name">{f.name}</span>
              <span className="small muted">{f.total_count.toLocaleString()}</span>
            </button>
          </li>
        );
      })}
    </ul>
  );
}
