/**
 * Add to album (key A, Actions › Add to album…; Spec 7, Saved filters and Add to album; board
 * AddToAlbum): a picker of albums for the selected photos, recent albums first. Filter albums are
 * left out, because a filter decides what they hold. Picking an album that only holds other albums
 * offers to make a new album inside it. Adding offers Undo (the photos that were not in before).
 */
import { Lock, Plus, Search, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { call } from "../api/client";
import { combineFilters, makeFilter } from "../api/filters";
import type { AlbumDetail, AlbumNode } from "../api/types";
import { useNotices } from "../state/notices";
import { AlbumIcon } from "./icons";
import { NewAlbumDialog } from "./NewAlbumDialog";
import { loadAlbums, photoWords } from "./tree";

const MAX_CHECK = 1000;
/** Up to this many photos, every album row says how many of them it holds ("All 3 in", "1 of 3 in"). */
const MAX_ROWS_CHECK = 100;

function depthOf(a: AlbumNode): number {
  return Math.max(0, a.path.length - 1);
}

export function AddToAlbum({ ids, onDone, onClose }: { ids: number[]; onDone: () => void; onClose: () => void }) {
  const { notify, fail } = useNotices();
  const [albums, setAlbums] = useState<AlbumNode[] | null>(null);
  const [recent, setRecent] = useState<AlbumNode[]>([]);
  const [text, setText] = useState("");
  const [found, setFound] = useState<AlbumNode[] | null>(null);
  const [picked, setPicked] = useState<AlbumNode | null>(null);
  const [alreadyIn, setAlreadyIn] = useState<number[] | null>(null);
  const [making, setMaking] = useState<{ parent: number | null } | null>(null);
  const [token, setToken] = useState(0);
  const [held, setHeld] = useState<Map<number, number>>(new Map());

  // How many of the photos each hand-picked album holds already, for every row.
  useEffect(() => {
    let live = true;
    if (ids.length > MAX_ROWS_CHECK) return;
    Promise.all(ids.map((id) => call("albums/list_photo_albums", { photo_id: id }).catch(() => [])))
      .then((all) => {
        const m = new Map<number, number>();
        for (const list of all) for (const a of list) if (a.membership === "hand_picked") m.set(a.album_id, (m.get(a.album_id) ?? 0) + 1);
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
    loadAlbums(false)
      .then(setAlbums)
      .catch((e) => {
        fail(e, "Albums");
        setAlbums([]);
      });
    call("albums/list_recent_albums", { page_size: 5 })
      .then((p) => setRecent(p.items))
      .catch(() => setRecent([]));
  }, [fail, token]);

  useEffect(() => {
    let live = true;
    if (!text.trim()) {
      setFound(null);
      return;
    }
    const t = setTimeout(() => {
      call("albums/find_albums", { text: text.trim(), include_filter_albums: false, page_size: 100 })
        .then((p) => live && setFound(p.items))
        .catch(() => live && setFound([]));
    }, 150);
    return () => {
      live = false;
      clearTimeout(t);
    };
  }, [text]);

  // Which of the photos are in the picked album already ("1 of 3 in"), so Undo takes out only the new ones.
  useEffect(() => {
    let live = true;
    setAlreadyIn(null);
    if (!picked || picked.membership !== "hand_picked" || ids.length > MAX_CHECK) return;
    const own = makeFilter([{ type: "rule", kind: "in_album", album_ids: [picked.album_id], include_sub_albums: false }]);
    const chosen = makeFilter([{ type: "rule", kind: "photo_ids", photo_ids: ids }]);
    call("filters/list_photos", { filter: combineFilters(chosen, own), page_size: Math.max(1, ids.length) })
      .then((p) => live && setAlreadyIn(p.items.map((x) => x.photo_id)))
      .catch(() => live && setAlreadyIn(null));
    return () => {
      live = false;
    };
  }, [picked, ids]);

  const list = found ?? albums ?? [];
  const toAdd = alreadyIn ? ids.length - alreadyIn.length : ids.length;
  const selectedWords = `${ids.length.toLocaleString()} photo${ids.length === 1 ? "" : "s"} selected`;

  const add = async () => {
    if (!picked) {
      notify("Choose an album first: click one in the list, or find it by name.");
      return;
    }
    if (picked.membership === "none") {
      notify(`${picked.name} holds other albums only. Make a new album inside it to add photos.`, "warn");
      return;
    }
    if (alreadyIn && toAdd === 0) {
      notify(`All ${photoWords(ids.length)} are in ${picked.name} already.`);
      return;
    }
    try {
      const r = await call("albums/add_to_album", { album_id: picked.album_id, photo_ids: ids });
      const before = new Set(alreadyIn ?? []);
      const added = alreadyIn ? ids.filter((id) => !before.has(id)) : null;
      const album = picked;
      const failed = r.failed.length ? ` ${r.failed.length} could not be added: ${r.failed[0].reason}` : "";
      notify(
        `${photoWords(r.changed)} added to ${album.path.join(" › ")}.${failed}`,
        r.failed.length ? "warn" : "done",
        added && added.length
          ? {
              label: "Undo",
              run: () =>
                void call("albums/remove_from_album", { album_id: album.album_id, photo_ids: added })
                  .then(() => {
                    notify(`Took ${photoWords(added.length)} back out of ${album.name}.`, "done");
                    onDone();
                  })
                  .catch((e) => fail(e, "Undo")),
            }
          : undefined,
      );
      onDone();
      onClose();
    } catch (e) {
      fail(e, "Add to album");
    }
  };

  const row = (a: AlbumNode, key: string, depth: number, label = a.name) => {
    const on = picked?.album_id === a.album_id;
    const n = on && alreadyIn ? alreadyIn.length : (held.get(a.album_id) ?? 0);
    const inWords = n ? (n === ids.length ? `All ${ids.length} in` : `${n} of ${ids.length} in`) : a.membership === "none" ? "Holds albums" : "";
    return (
      <li key={key}>
        <button className={`al-pick${on ? " on" : ""}`} style={{ paddingLeft: 10 + depth * 16 }} aria-pressed={on} onClick={() => setPicked(a)}>
          <AlbumIcon membership={a.membership} />
          <span className="al-pick-name">{label}</span>
          {a.is_protected && <Lock size={11} className="al-mark" aria-label="Protected" />}
          <span className={`small ${inWords.startsWith("All") ? "al-green" : "muted"}`}>{inWords}</span>
        </button>
      </li>
    );
  };

  const recentRows = useMemo(() => recent.filter((a) => a.membership !== "filter"), [recent]);

  if (making) {
    return (
      <NewAlbumDialog
        parentId={making.parent}
        onClose={() => setMaking(null)}
        onMade={(a: AlbumDetail) => {
          setToken((t) => t + 1);
          setPicked(a);
        }}
      />
    );
  }

  const button = !picked
    ? "Choose an album"
    : picked.membership === "none"
      ? `Make a new album inside ${picked.name}`
      : `Add ${photoWords(toAdd)} to ${picked.name}`;

  const words = ids.length === 1 ? "1 photo" : `${ids.length.toLocaleString()} photos`;
  return (
    <div className="al-pop-back" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="al-pop" role="dialog" aria-label={`Add ${words} to an album`} aria-modal="true">
        <div className="al-pop-head">
          <strong>Add {selectedWords} to an album</strong>
          <span className="spacer" />
          <button className="btn ghost" aria-label="Close" onClick={onClose}>
            <X size={14} />
          </button>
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
                {recentRows.map((a) => row(a, `r${a.album_id}`, 0, a.path.join(" › ")))}
              </ul>
            </>
          )}
          {albums === null ? (
            <p className="muted al-pad">Loading…</p>
          ) : !list.length ? (
            <p className="muted al-pad">{found ? "No album has that name." : "No albums yet. + New album makes one."}</p>
          ) : (
            <ul className="al-picks" aria-label="Albums">
              {list.map((a) => row(a, `a${a.album_id}`, found ? 0 : depthOf(a), found ? a.path.join(" › ") : a.name))}
            </ul>
          )}
        </div>
        <p className="muted small al-pop-note">Filter albums aren't listed: a filter decides what they hold.</p>
        <div className="al-pop-foot">
          {picked && picked.membership === "hand_picked" && <p className="muted small">Writes the tag Albums › {picked.path.join(" › ")}</p>}
          {picked && picked.membership === "none" && <p className="al-amber small">{picked.name} holds other albums only. Make a new album inside it for these photos.</p>}
          <div className="al-row-gap">
            <button className="link al-add" onClick={() => setMaking({ parent: picked?.membership === "none" ? picked.album_id : null })}>
              <Plus size={13} /> New album
            </button>
            <span className="spacer" />
            <button className="btn ghost" onClick={onClose}>
              Cancel
            </button>
            <button className="btn primary" onClick={() => (picked?.membership === "none" ? setMaking({ parent: picked.album_id }) : void add())}>
              {button}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
