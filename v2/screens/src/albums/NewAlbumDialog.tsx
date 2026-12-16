/**
 * New album… (Albums menu, and + New album in Add to album): name it, put it somewhere in the tree
 * and choose how it gets its photos. A filter album will not be made until where its filter looks
 * is chosen (Spec 7, Album tree editor). Made at once with albums.create_album.
 */
import { useEffect, useMemo, useState } from "react";
import { call } from "../api/client";
import type { AlbumDetail, AlbumNode, Membership, Scope } from "../api/types";
import { Modal } from "../components/Dialogs";
import { useNotices } from "../state/notices";
import { ParentChips, SavedFilterPicker, ScopeChoice, Switch, useSavedFilter } from "./parts";
import { MEMBERSHIP_WORDS, loadAlbums } from "./tree";

export function NewAlbumDialog({ parentId = null, onMade, onClose }: { parentId?: number | null; onMade: (a: AlbumDetail) => void; onClose: () => void }) {
  const { notify, fail } = useNotices();
  const [albums, setAlbums] = useState<AlbumNode[]>([]);
  const [name, setName] = useState("");
  const [parent, setParent] = useState<number | null>(parentId);
  const [membership, setMembership] = useState<Membership>("hand_picked");
  const [filterId, setFilterId] = useState<number | null>(null);
  const [scope, setScope] = useState<Scope | null>(null);
  const [writeTags, setWriteTags] = useState(false);
  const filter = useSavedFilter(filterId);

  useEffect(() => {
    loadAlbums()
      .then(setAlbums)
      .catch((e) => fail(e, "Albums"));
  }, [fail]);

  const byId = useMemo(() => new Map(albums.map((a) => [a.album_id, a])), [albums]);
  const parentAlbum = parent === null ? undefined : byId.get(parent);
  let topAlbum = parentAlbum;
  while (topAlbum && topAlbum.parent_id !== null && byId.has(topAlbum.parent_id)) topAlbum = byId.get(topAlbum.parent_id);
  const options = [{ id: null, path: "Top level" }, ...albums.map((a) => ({ id: a.album_id as number | null, path: a.path.join(" › ") }))];

  // A top-level filter album can only look in the whole archive; a new parent may change the choice.
  useEffect(() => setScope((s) => (parent === null && s && s !== "archive" ? null : s)), [parent]);

  const problem = !name.trim()
    ? "Type a name for the album first."
    : name.includes("|")
      ? "An album name cannot contain |."
      : name.trim().length > 100
        ? "An album name can be at most 100 characters."
        : membership !== "filter" && parentAlbum?.membership === "filter"
          ? `${parentAlbum.name} is a filter album: only filter albums can go inside it.`
          : membership === "filter" && filterId === null
            ? "Choose the saved filter that decides its photos."
            : membership === "filter" && !scope
              ? "Choose where its filter looks."
              : null;

  const make = async () => {
    if (problem) {
      notify(problem, "warn");
      return;
    }
    try {
      const made = await call("albums/create_album", {
        album: {
          name: name.trim(),
          parent_id: parent,
          membership,
          ...(membership === "filter" ? { filter_id: filterId, scope, write_tags: writeTags } : {}),
        },
      });
      notify(`Made the album ${made.path.join(" › ")}.`, "done");
      onMade(made);
      onClose();
    } catch (e) {
      fail(e, "New album");
    }
  };

  const label = !name.trim() ? "Make album" : membership === "filter" && !scope ? "Choose where its filter looks" : `Make album ${name.trim()}`;

  return (
    <Modal
      title="New album"
      onClose={onClose}
      className="al-dialog"
      foot={
        <>
          <span className="spacer" />
          <button className="btn ghost" onClick={onClose}>
            Cancel
          </button>
          <button className={`btn ${problem ? "al-amber-btn" : "primary"}`} onClick={() => void make()}>
            {label}
          </button>
        </>
      }
    >
      <label className="al-field">
        <span>Album name</span>
        <input className="input wide" autoFocus aria-label="Album name" value={name} onChange={(e) => setName(e.target.value)} onKeyDown={(e) => e.key === "Enter" && void make()} />
      </label>
      <ParentChips options={options} value={parent} onChange={setParent} />
      <div className="al-section">
        <div className="al-head">
          <strong>How it gets its photos</strong>
        </div>
        <div className="al-kinds" role="radiogroup" aria-label="How it gets its photos">
          {(Object.keys(MEMBERSHIP_WORDS) as Membership[]).map((m) => (
            <button key={m} role="radio" aria-checked={membership === m} className={`al-kind${membership === m ? " on" : ""}`} onClick={() => setMembership(m)}>
              <strong>{MEMBERSHIP_WORDS[m].title}</strong>
              <span className="muted small">{MEMBERSHIP_WORDS[m].note}</span>
            </button>
          ))}
        </div>
      </div>
      {membership === "filter" && (
        <>
          <SavedFilterPicker value={filterId} onChange={setFilterId} />
          <ScopeChoice
            name="new-scope"
            filter={filter}
            parent={parentAlbum ? { id: parentAlbum.album_id, name: parentAlbum.name } : null}
            top={topAlbum ? { id: topAlbum.album_id, name: topAlbum.name } : null}
            value={scope}
            onChange={setScope}
          />
          <Switch on={writeTags} label="Write as tags" note="Off: shown in the app only. On: the album's path goes into the files as tags." onToggle={() => setWriteTags((w) => !w)} />
        </>
      )}
      {membership === "hand_picked" && <p className="muted small">Hand-picked albums always write their path into the photos as a tag.</p>}
    </Modal>
  );
}
