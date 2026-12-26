/**
 * The Issues box's "This file is damaged" (CC-103; Needs review › Damaged files): what is wrong with the file, in
 * the import's own words, then Keep it as it is (stop asking, with Undo) or Move to Trash (the Trash window, at
 * Marked to delete, offering this photo). The file's Details line and its thumbnail mark stay after Keep: the
 * file is still damaged.
 */
import { call } from "../api/client";
import { useNotices } from "../state/notices";

/** Ask Photo Review to open Trash at "Marked to delete", offering these photos (PhotoReview listens). */
export function openTrashFor(ids: number[]): void {
  window.dispatchEvent(new CustomEvent("pyphoto:trash", { detail: ids }));
}

export const DAMAGED_WHY = "It was copied as it is. Keep it as it is, or move it to Trash.";

export function DamagedIssue({ photoId, onChanged }: { photoId: number; onChanged: () => void }) {
  const { notify, fail } = useNotices();
  const keep = async () => {
    try {
      const r = await call("imports/set_damaged_files_kept", { photo_ids: [photoId] });
      if (r.failed.length) {
        notify(r.failed[0].reason, "info");
        return;
      }
      onChanged();
      notify("Kept as it is; it will not be asked about again.", "done", {
        label: "Undo",
        run: () =>
          call("imports/set_damaged_files_kept", { photo_ids: [photoId], kept: false }).then(() => {
            onChanged();
            return "Undone: it is in Damaged files again.";
          }),
      });
    } catch (e) {
      fail(e, "Keeping it as it is");
    }
  };
  return (
    <div className="row-gap">
      <button className="btn primary" onClick={() => void keep()}>
        Keep it as it is
      </button>
      <button className="btn" onClick={() => openTrashFor([photoId])}>
        Move to Trash…
      </button>
    </div>
  );
}
