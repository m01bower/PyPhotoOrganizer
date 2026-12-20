/**
 * Remove from album, the same from the Albums tab and from an album opened in the Photos sidebar: the photos leave
 * the album and stay in the archive, with Undo. An album made from a folder tree lets go of photos put in its folders
 * by hand (CC-069); those from the drive stay, and the engine says why.
 */
import { call } from "../api/client";
import type { AlbumDetail } from "../api/types";
import { reasonsWords } from "../state/failureWords";
import type { Tone } from "../state/notices";
import { photoWords } from "./tree";

type Notify = (text: string, tone?: Tone, action?: { label: string; run: () => unknown }) => void;

/** True when the album's photos can be taken out one by one (a smart album's rules decide instead). */
export function canTakeOut(a: Pick<AlbumDetail, "membership" | "is_folder_tree"> | null): boolean {
  return !!a && (a.is_folder_tree || a.membership === "hand_picked");
}

/** Take the photos out. `done` runs after the change and after its Undo. True when something changed. */
export async function takeOutOfAlbum(album: AlbumDetail, ids: number[], notify: Notify, fail: (e: unknown, what: string) => void, done: () => void): Promise<boolean> {
  if (!ids.length) {
    notify("Choose photos first: click one in the album, or Ctrl+A for all. Then Remove from album takes them out.");
    return false;
  }
  try {
    const r = await call("albums/remove_from_album", { album_id: album.album_id, photo_ids: ids });
    const stayed = r.failed.length ? ` ${photoWords(r.failed.length)} stayed: ${reasonsWords(r.failed)}.` : "";
    if (!r.changed) {
      notify(r.failed.length ? `Those photos stay in ${album.name}: ${reasonsWords(r.failed)}.` : `Those photos are not in ${album.name} itself; they may be in an album inside it.`, "info");
      return false;
    }
    const failed = new Set(r.failed.map((f) => f.id));
    const out = ids.filter((id) => !failed.has(id));
    const back = () => (album.is_folder_tree ? call("albums/undo_album_change", { album_id: album.album_id }) : call("albums/add_to_album", { album_id: album.album_id, photo_ids: out }));
    notify(`${photoWords(r.changed)} taken out of ${album.name}. They stay in your archive.${stayed}`, r.failed.length ? "warn" : "done", {
      label: "Undo",
      run: () => back().then(done),
    });
    done();
    return true;
  } catch (e) {
    fail(e, "Remove from album");
    return false;
  }
}
