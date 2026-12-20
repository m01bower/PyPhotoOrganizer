/**
 * + New album in Add to album: name a hand-picked album and choose what it sits inside (the album
 * picked in the list, or the top level). Made at once with albums.create_album. New albums and new
 * smart albums are otherwise made on the Albums tab (D-44).
 */
import { useEffect, useRef, useState } from "react";
import { call } from "../api/client";
import type { AlbumDetail, AlbumNode } from "../api/types";
import { Modal } from "../components/Dialogs";
import { useNotices } from "../state/notices";
import { undoTreeChange } from "./albumUndo";
import { InsideChoice } from "./InsideChoice";
import { loadAlbums, photoWords } from "./tree";

export function nameProblem(name: string): string | null {
  return !name.trim()
    ? "Type a name for the album first."
    : name.includes("|")
      ? "An album name cannot contain |."
      : name.trim().length > 100
        ? "An album name can be at most 100 characters."
        : null;
}

export function NewAlbumDialog({ parentId = null, adding = 0, onMade, onClose }: {
  parentId?: number | null;
  /** How many photos onMade puts in it: the button says so, and what went in is said after. */
  adding?: number;
  /** Puts them in. True when it said what happened, with one Undo for the album and its photos. */
  onMade: (a: AlbumDetail) => boolean | Promise<boolean>;
  onClose: () => void;
}) {
  const { notify, fail } = useNotices();
  const [albums, setAlbums] = useState<AlbumNode[]>([]);
  const [name, setName] = useState("");
  const [parent, setParent] = useState<number | null>(parentId);

  useEffect(() => {
    loadAlbums()
      .then(setAlbums)
      .catch((e) => fail(e, "Albums"));
  }, [fail]);

  const making = useRef(false);
  const make = async () => {
    const problem = nameProblem(name);
    if (problem) return notify(problem, "warn");
    if (making.current) return; // Enter twice makes one album
    making.current = true;
    try {
      const made = await call("albums/create_album", { album: { name: name.trim(), parent_id: parent, membership: "hand_picked" } });
      if (!(await onMade(made))) notify(`Made the album ${made.path.join(" › ")}.`, "done", { label: "Undo", run: undoTreeChange(made.album_id) });
      onClose();
    } catch (e) {
      fail(e, "New album");
    } finally {
      making.current = false;
    }
  };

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
          <button className="btn primary" onClick={() => void make()}>
            {adding ? `Make the album and add ${photoWords(adding)}` : "Create album"}
          </button>
        </>
      }
    >
      <label className="al-field">
        <span>Name</span>
        <input className="input wide" autoFocus aria-label="Name" placeholder="Name this album" value={name} onChange={(e) => setName(e.target.value)} onKeyDown={(e) => e.key === "Enter" && void make()} />
      </label>
      <InsideChoice albums={albums} value={parent} onChange={setParent} smart={false} />
    </Modal>
  );
}
