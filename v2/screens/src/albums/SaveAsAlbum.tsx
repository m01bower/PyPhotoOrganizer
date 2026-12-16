/**
 * Save as album (Filter menu; Spec 7, Saved filters and Add to album; board SaveAsAlbum): the
 * filter in use becomes a saved filter named after the album and a filter album pointing to it,
 * holding whatever matches, now and later. It will not finish until where its filter looks is
 * chosen. One call: albums.create_album_from_filter.
 */
import { useEffect, useMemo, useState } from "react";
import { call } from "../api/client";
import type { AlbumDetail, AlbumNode, Filter, Scope } from "../api/types";
import { Modal } from "../components/Dialogs";
import { useNotices } from "../state/notices";
import { ParentChips, ScopeChoice } from "./parts";
import { loadAlbums, photoWords } from "./tree";

export function SaveAsAlbum({ filter, onMade, onClose }: { filter: Filter; onMade: (a: AlbumDetail) => void; onClose: () => void }) {
  const { notify, fail } = useNotices();
  const [albums, setAlbums] = useState<AlbumNode[]>([]);
  const [name, setName] = useState("");
  const [parent, setParent] = useState<number | null>(null);
  const [scope, setScope] = useState<Scope | null>(null);
  const [found, setFound] = useState<{ count: number; description: string } | null>(null);

  useEffect(() => {
    loadAlbums()
      .then(setAlbums)
      .catch((e) => fail(e, "Albums"));
    call("filters/preview_filter", { filter })
      .then((p) => {
        setFound(p);
        setName((n) => n || p.description.replace(/\|/g, " ").slice(0, 100));
      })
      .catch(() => setFound(null));
  }, [filter, fail]);

  const byId = useMemo(() => new Map(albums.map((a) => [a.album_id, a])), [albums]);
  const parentAlbum = parent === null ? undefined : byId.get(parent);
  let topAlbum = parentAlbum;
  while (topAlbum && topAlbum.parent_id !== null && byId.has(topAlbum.parent_id)) topAlbum = byId.get(topAlbum.parent_id);
  useEffect(() => setScope((s) => (parent === null && s && s !== "archive" ? null : s)), [parent]);

  const problem = !name.trim()
    ? "Type a name for the album first."
    : name.includes("|")
      ? "An album name cannot contain |."
      : name.trim().length > 100
        ? "An album name can be at most 100 characters."
        : !scope
          ? "Choose where its filter looks."
          : null;

  const save = async () => {
    if (problem) {
      notify(problem, "warn");
      return;
    }
    try {
      const made = await call("albums/create_album_from_filter", { name: name.trim(), filter, parent_id: parent, scope });
      notify(`Saved as the filter album ${made.path.join(" › ")}, with ${photoWords(made.photo_count)}.`, "done");
      onMade(made);
      onClose();
    } catch (e) {
      fail(e, "Save as album");
    }
  };

  return (
    <Modal
      title="Save as album"
      onClose={onClose}
      className="al-dialog"
      foot={
        <>
          {problem && <span className="al-amber">{problem}</span>}
          <span className="spacer" />
          <button className="btn ghost" onClick={onClose}>
            Cancel
          </button>
          <button className={`btn ${problem ? "al-amber-btn" : "primary"}`} onClick={() => void save()}>
            {scope ? "Save as album" : "Choose where its filter looks"}
          </button>
        </>
      }
    >
      <p className="muted">
        Makes a filter album: the filter is saved under the album's name, and the album holds whatever matches, now and later.
        {found && ` The filter finds ${photoWords(found.count)} now.`}
      </p>
      <label className="al-field">
        <span>Album name</span>
        <input className="input wide" autoFocus aria-label="Album name" value={name} onChange={(e) => setName(e.target.value)} />
      </label>
      <p className="muted small">Filter saved as: {name.trim() || "(the album's name)"}</p>
      <ParentChips options={[{ id: null, path: "Top level" }, ...albums.map((a) => ({ id: a.album_id as number | null, path: a.path.join(" › ") }))]} value={parent} onChange={setParent} />
      <ScopeChoice
        name="save-scope"
        filter={filter}
        parent={parentAlbum ? { id: parentAlbum.album_id, name: parentAlbum.name } : null}
        top={topAlbum ? { id: topAlbum.album_id, name: topAlbum.name } : null}
        value={scope}
        onChange={setScope}
      />
    </Modal>
  );
}
