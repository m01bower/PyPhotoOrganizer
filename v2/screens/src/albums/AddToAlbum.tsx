/**
 * Add to album (key A, right-click › Add to album…; Spec 7, Saved filters and Add
 * to album; board AddToAlbum; CC-069): every album, both kinds, as the album tree, recent albums first.
 * - A hand-picked album takes the photos (Undo takes out only the ones that were not in before).
 * - The albums are a tree like the left panel's (PickTree, shared with Move to album folder…): closed at first,
 * opened with the arrow. A folder-tree album opens with its arrow to its folders, at every depth: pick the album (its top folder)
 *   or a folder. The photos go into that folder as files into a folder: they get the album and the
 *   folder's tags; the original files never move.
 * - A smart album whose rules look for tags: the photos get those tags (the footer names them).
 * - A smart album whose rules can't be met that way (dates, places, folders…) is listed with the reason,
 *   and can't be chosen. + New album makes a hand-picked album inside the one chosen.
 */
import { windowOver } from "../state/keyScope";
import { Folder, Lock, Plus, Search } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { call } from "../api/client";
import type { AlbumDetail, AlbumFolder, AlbumTarget } from "../api/types";
import { useNotices } from "../state/notices";
import { AlbumIcon } from "./icons";
import { undoTreeChange } from "./albumUndo";
import { NewAlbumDialog } from "./NewAlbumDialog";
import { photoWords } from "./tree";
import { CloseButton } from "../components/CloseButton";
import { PickTree, useOpenLines, type PickNode } from "./PickTree";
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
  const { opened, toggle } = useOpenLines();
  /** A folder-tree album's folders, loaded when its line is first opened. */
  const [folderLists, setFolderLists] = useState<Map<number, AlbumFolder[]>>(new Map());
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
      if (e.key === "Escape" && !making && !windowOver(".al-pop")) {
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

  const inWordsOf = (t: AlbumTarget) => {
    const n = held.get(t.album_id) ?? 0;
    return n ? (n === ids.length ? `All ${ids.length} in` : `${n} of ${ids.length} in`) : "";
  };
  /** One album's line (and, when it is a folder-tree album, its folders' lines below it). */
  const albumLines = (t: AlbumTarget, prefix: string, depth: number, label: string, children: boolean): PickNode[] => {
    const tree = t.add_by === "folder";
    const inWords = inWordsOf(t);
    const out: PickNode[] = [
      {
        key: `${prefix}${t.album_id}`,
        depth,
        label,
        hasChildren: children || tree,
        icon: <AlbumIcon membership={t.membership} />,
        after: t.is_protected ? <Lock size={11} className="al-mark" aria-label="Protected" /> : undefined,
        note: t.add_by === "none" ? <span className="small muted">Can't take photos</span> : <span className={`small ${inWords.startsWith("All") ? "al-green" : "muted"}`}>{inWords}</span>,
        muted: t.add_by === "none",
        title: t.reason ?? undefined,
      },
    ];
    if (tree && opened.has(`${prefix}${t.album_id}`)) {
      const folders = folderLists.get(t.album_id);
      if (!folders) out.push({ key: `${prefix}${t.album_id}\u0001loading`, depth: depth + 1, label: "Loading folders…", hasChildren: false, muted: true });
      else
        for (const f of folders)
          if (f.depth > 0)
            out.push({
              key: `${prefix}${t.album_id}\u0001${f.folder}`,
              depth: depth + f.depth,
              label: f.name,
              hasChildren: f.has_children,
              icon: <Folder size={15} aria-hidden="true" />,
              note: <span className="small muted">{f.total_count.toLocaleString()}</span>,
            });
    }
    return out;
  };
  const treeNodes = useMemo<PickNode[]>(() => {
    const list = found ?? targets ?? [];
    const parents = new Set(list.map((t) => t.parent_id));
    return list.flatMap((t) => (found ? albumLines(t, "a", 0, t.path.join(" › "), false) : albumLines(t, "a", t.depth, t.name, parents.has(t.album_id))));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [found, targets, opened, folderLists, held]);
  const recentNodes = useMemo<PickNode[]>(
    () => recentRows.flatMap((t) => albumLines(t, "r", 0, t.path.join(" › "), false)),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [recentRows.map((t) => t.album_id).join(","), opened, folderLists, held],
  );
  /** A line's key → its album and folder. */
  const lineOf = (key: string): { target: AlbumTarget; folder: string | null } | null => {
    const [head, folder] = key.split("\u0001");
    const t = byId.get(Number(head.slice(1)));
    if (!t || folder === "loading") return null;
    return { target: t, folder: folder ?? (t.add_by === "folder" ? "" : null) };
  };
  const pickedKey = picked ? `${picked.target.album_id}${picked.folder ? `\u0001${picked.folder}` : ""}` : null;
  const openLine = (key: string) => {
    toggle(key);
    const line = lineOf(key);
    if (!line || line.folder || line.target.add_by !== "folder" || folderLists.has(line.target.album_id)) return;
    const id = line.target.album_id;
    call("albums/list_album_folders", { album_id: id })
      .then((f) => setFolderLists((m) => new Map(m).set(id, f)))
      .catch(() => setFolderLists((m) => new Map(m).set(id, [])));
  };
  const pickLine = (key: string) => {
    const line = lineOf(key);
    if (line) choose(line.target, line.folder);
  };
  const confirmLine = (key: string) => {
    const line = lineOf(key);
    if (!line || line.target.add_by === "none") return;
    setPicked({ target: line.target, folder: line.target.add_by === "folder" ? (line.folder ?? "") : null });
    void putInAlbum(line.target, line.target.add_by === "folder" ? (line.folder ?? "") : null, ids, notify, fail, onDone).then((ok) => ok && onClose());
  };
  if (making) {
    return (
      <NewAlbumDialog
        parentId={making.parent}
        onClose={() => setMaking(null)}
        adding={ids.length}
        onMade={async (a: AlbumDetail) => {
          // Made from here, so the photos go in at once: no second press (it was easy to leave the album empty).
          const target: AlbumTarget = { album_id: a.album_id, name: a.name, parent_id: a.parent_id, path: a.path, depth: a.path.length - 1, membership: a.membership, is_folder_tree: false, is_protected: a.is_protected, add_by: "photos", tags: [], reason: null };
          // The album and the photos put in it are one change: one Undo takes the album away again.
          const said: Parameters<typeof notify>[] = [];
          if (await putInAlbum(target, null, ids, (...m) => void said.push(m), fail, onDone)) {
            const [, tone] = said[said.length - 1] ?? [];
            notify(`Made the album ${a.path.join(" › ")} with ${photoWords(ids.length)} in it.`, tone ?? "done", { label: "Undo", run: () => undoTreeChange(a.album_id)().then(onDone) });
            onClose();
            return true;
          }
          said.forEach((m) => notify(...m));
          setToken((t) => t + 1); // the photos did not go in (said already): the album is there, chosen, to try again
          setPicked({ target, folder: null });
          return false;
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
              <div className="al-recent">
                <PickTree nodes={recentNodes} label="Recent albums" picked={pickedKey && `r${pickedKey}`} opened={opened} onToggle={openLine} onPick={pickLine} onConfirm={confirmLine} />
              </div>
            </>
          )}
          {targets === null ? (
            <p className="muted al-pad">Loading…</p>
          ) : !list.length ? (
            <p className="muted al-pad">{found ? "No album has that name." : "No albums yet. + New album makes one."}</p>
          ) : (
            <PickTree nodes={treeNodes} label="Albums" picked={pickedKey && `a${pickedKey}`} opened={opened} onToggle={openLine} onPick={pickLine} onConfirm={confirmLine} />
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
