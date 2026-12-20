/**
 * Save as smart album (the Photos filter bar; mockup frame 8): name it, choose what it sits inside,
 * and read what it will hold as one sentence with today's count. Create smart album makes a smart
 * album with its own copy of the rules (albums.create_album_from_filter); no saved filter is made.
 * When the bar came from a smart album's Open in Photos, "Update <album>'s rules" saves the bar back
 * into that album instead.
 */
import { Check, RefreshCw } from "lucide-react";
import { Fragment, useEffect, useState } from "react";
import { call } from "../api/client";
import type { AlbumDetail, AlbumNode, Filter } from "../api/types";
import { makeFilter } from "../api/filters";
import { undoTreeChange } from "./albumUndo";
import { useNotices } from "../state/notices";
import { InsideChoice } from "./InsideChoice";
import { nameProblem } from "./NewAlbumDialog";
import { holdParts, loadAlbums, photoWords } from "./tree";

export function SaveSmartAlbum({ filter, fromAlbum, onMade, onClose }: {
  /** The whole filter shown in Photos; null when every photo is shown. */
  filter: Filter | null;
  /** The smart album whose rules the bar was opened from. */
  fromAlbum?: { id: number; name: string } | null;
  onMade: (a: AlbumDetail) => void;
  onClose: () => void;
}) {
  const { notify, fail } = useNotices();
  const [albums, setAlbums] = useState<AlbumNode[]>([]);
  const [name, setName] = useState("");
  const [parent, setParent] = useState<number | null>(null);
  const [count, setCount] = useState<number | null>(null);

  useEffect(() => {
    loadAlbums()
      .then(setAlbums)
      .catch(() => setAlbums([]));
  }, []);
  useEffect(() => {
    let live = true;
    if (!filter) return;
    call("filters/preview_filter", { filter })
      .then((p) => live && setCount(p.count))
      .catch(() => live && setCount(null));
    return () => {
      live = false;
    };
  }, [filter]);

  const parts = holdParts(filter);
  const create = async () => {
    if (!filter || !parts.length) return notify("Set up a search on the bar first: click a word such as Date or Rating. The smart album keeps those rules.");
    const problem = nameProblem(name);
    if (problem) return notify(problem, "warn");
    try {
      const a = await call("albums/create_album_from_filter", { name: name.trim(), filter, parent_id: parent });
      notify(`Made the smart album ${a.path.join(" › ")} with ${photoWords(a.photo_count)}. New ones that match join by themselves.`, "done", { label: "Undo", run: undoTreeChange(a.album_id) });
      onMade(a);
      onClose();
    } catch (e) {
      fail(e, "Save as smart album");
    }
  };
  const update = async () => {
    if (!fromAlbum) return;
    if (!filter || !parts.length) return notify(`A smart album needs at least one rule. Set one on the bar, or open ${fromAlbum.name} on the Albums tab.`);
    try {
      const before = await call("albums/get_album", { album_id: fromAlbum.id });
      const a = await call("albums/update_album", { album_id: fromAlbum.id, changes: { rules: filter } });
      notify(`Saved the rules of ${a.name}: it holds ${photoWords(a.photo_count)} now.`, "done", {
        label: "Undo",
        run: () => call("albums/update_album", { album_id: a.album_id, changes: { rules: before.rules ?? makeFilter() } }),
      });
      onMade(a);
      onClose();
    } catch (e) {
      fail(e, "Update the rules");
    }
  };

  return (
    <div className="al-save" onKeyDown={(e) => e.stopPropagation()}>
      <strong className="al-save-title">Save as smart album</strong>
      <label className="al-field">
        <span>Name</span>
        <input className="input wide" autoFocus aria-label="Name" placeholder="Name this album" value={name} onChange={(e) => setName(e.target.value)} onKeyDown={(e) => e.key === "Enter" && void create()} />
      </label>
      <InsideChoice albums={albums} value={parent} onChange={setParent} smart />
      <p className="al-hold">
        {parts.length ? (
          <>
            It will hold photos{" "}
            {parts.map((p, i) => (
              <Fragment key={i}>
                {i > 0 && ", "}
                <strong>{p}</strong>
              </Fragment>
            ))}
            . {count === null ? "" : `${photoWords(count)} today, `}and new ones join by themselves.
          </>
        ) : (
          "There is no search on the bar yet: click a word such as Date, Tags or Rating, and the smart album keeps those rules."
        )}
      </p>
      <div className="al-row-gap">
        <button className="btn primary" onClick={() => void create()}>
          <Check size={13} aria-hidden="true" /> Create smart album
        </button>
        <button className="btn ghost" onClick={onClose}>
          Cancel
        </button>
      </div>
      {fromAlbum && (
        <button className="link al-update" onClick={() => void update()}>
          <RefreshCw size={12} aria-hidden="true" /> Update {fromAlbum.name}’s rules
        </button>
      )}
      <p className="muted small">Want to choose photos by hand? Select them and pick Add to album.</p>
    </div>
  );
}
