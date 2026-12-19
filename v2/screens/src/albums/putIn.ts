/**
 * Putting photos into an album, whatever kind it is (CC-069), the same way from Add to album…, a drop on an
 * album in the Albums tab, and a drop on a folder in either left panel:
 * - a hand-picked album holds them (Undo takes out only the ones that were not in before);
 * - a folder-tree album holds them in a folder, as a file put in a folder: they get the album and the
 *   folder's tags, the original files never move (Undo album change takes them out again);
 * - a smart album whose rules look for tags: the photos get those tags (Undo takes the tags back);
 * - any other smart album can't take photos: the notice says why, in plain words.
 */
import { call } from "../api/client";
import { makeFilter } from "../api/filters";
import type { AlbumTarget, FolderMoveResult } from "../api/types";
import { reasonsWords } from "../state/failureWords";
import { goneFromView } from "../state/useSelectionPrune";
import { photoWords } from "./tree";

type Notify = (text: string, tone?: "done" | "warn" | "info", action?: { label: string; run: () => void }) => void;

/** "Put 2 photos in Trips › Italy." / "Moved 3 photos to 1958." / both. */
export function folderPutWords(r: Pick<FolderMoveResult, "changed" | "added">, where: string): string {
  const moved = r.changed - (r.added ?? 0);
  if (!r.added) return `Moved ${photoWords(moved)} to ${where}.`;
  if (!moved) return `Put ${photoWords(r.added)} in ${where}. They get its tags; the original files stay where they are.`;
  return `Put ${photoWords(r.added)} in ${where} and moved ${photoWords(moved)} there.`;
}

/** "Old Bower Pictures › 1957 › (07) July". */
export function placeWords(t: Pick<AlbumTarget, "path">, folder: string | null): string {
  return [...t.path, ...(folder ? folder.split("/").filter(Boolean) : [])].join(" › ");
}

/** The tags a tag-driven album gives, in words: "Family › Anna". */
export function tagWords(tags: string[]): string {
  return tags.map((t) => t.split("|").join(" › ")).join(", ");
}

/** How one album takes photos, asked of the engine (every album, both kinds). */
export async function findTarget(albumId: number): Promise<AlbumTarget | undefined> {
  const all = await call("albums/list_album_targets", {});
  return all.find((t) => t.album_id === albumId);
}

/**
 * Put photos into an album (folder: a folder of a folder-tree album, "" its top; null for other albums).
 * Returns true when something changed. `done` runs after the change and after its Undo.
 */
export async function putInAlbum(target: AlbumTarget, folder: string | null, ids: number[], notify: Notify, fail: (e: unknown, what: string) => void, done: () => void): Promise<boolean> {
  if (!ids.length) {
    notify("Choose photos first: click one, or Ctrl+A for all. Then drag them onto an album or a folder.");
    return false;
  }
  const where = placeWords(target, folder);
  const undoWith = (fn: () => Promise<unknown>) => ({
    label: "Undo",
    run: () =>
      void fn().then(
        () => {
          notify(`Took ${where} back as it was.`, "done");
          done();
        },
        (e) => fail(e, "Undo"),
      ),
  });
  try {
    if (target.add_by === "none") {
      notify(`${target.name} can't take photos: ${target.reason ?? "its rules decide what it holds."}`, "warn");
      return false;
    }
    if (target.add_by === "folder") {
      const r = await call("albums/set_album_folder", { album_id: target.album_id, photo_ids: ids, folder: folder ?? "" });
      if (!r.changed) {
        notify(r.failed.length ? `Those photos could not be put in ${where}: ${reasonsWords(r.failed)}` : `${ids.length === 1 ? "That photo is" : "Those photos are"} in ${where} already.`, r.failed.length ? "warn" : "info");
        return false;
      }
      notify(
        `${folderPutWords(r, where)}${r.failed.length ? ` ${r.failed.length.toLocaleString()} could not be put there: ${reasonsWords(r.failed)}` : ""}`,
        r.failed.length ? "warn" : "done",
        undoWith(() => call("albums/undo_album_change", {})),
      );
      done();
      return true;
    }
    if (target.add_by === "tags") {
      const r = await call("albums/add_to_album", { album_id: target.album_id, photo_ids: ids });
      const failed = r.failed.length ? ` ${r.failed.length.toLocaleString()} not shown there yet: ${reasonsWords(r.failed)}` : "";
      if (!r.changed && !r.failed.length) {
        notify(`${ids.length === 1 ? "That photo is" : "Those photos are"} in ${where} already.`, "info");
        return false;
      }
      notify(
        `${photoWords(r.changed)} added to ${where}: they got the tag ${tagWords(target.tags)}.${failed}`,
        r.failed.length ? "warn" : "done",
        undoWith(() => call("ratings/undo_last_apply", {})),
      );
      done();
      return true;
    }
    // hand-picked: Undo takes out only the photos that were not in before
    const own = { ...makeFilter([{ type: "rule", kind: "in_album", album_ids: [target.album_id], include_sub_albums: false }]), include_in_review: true };
    const fresh = [...(await goneFromView(own, ids))];
    const r = await call("albums/add_to_album", { album_id: target.album_id, photo_ids: ids });
    if (!r.changed) {
      notify(r.failed.length ? `Those photos could not be added: ${reasonsWords(r.failed)}` : `${ids.length === 1 ? "That photo is" : "Those photos are"} in ${where} already.`, r.failed.length ? "warn" : "info");
      return false;
    }
    notify(
      `${photoWords(r.changed)} added to ${where}.${r.failed.length ? ` ${r.failed.length} could not be added: ${reasonsWords(r.failed)}` : ""}`,
      r.failed.length ? "warn" : "done",
      fresh.length ? undoWith(() => call("albums/remove_from_album", { album_id: target.album_id, photo_ids: fresh })) : undefined,
    );
    done();
    return true;
  } catch (e) {
    fail(e, "Add to album");
    return false;
  }
}
