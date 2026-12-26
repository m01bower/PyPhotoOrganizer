/**
 * The Issues box's "Small picture" (CC-101): the import kept a picture whose long side is under the photo
 * filter's "Ask about pictures smaller than" size (800 pixels). It may be a real photo, or a thumbnail or a
 * copy a messaging app made smaller. "Keep it" clears the question (copies.set_small_pictures_kept);
 * "Delete it" uses the usual delete flow (Red X, then the delete vault), with Undo.
 */
import { useState } from "react";
import { call } from "../api/client";
import type { PhotoSummary } from "../api/types";
import { useNotices } from "../state/notices";
import { sendToDeleteVault } from "../similar/CompareWindow";

/** The plain question, with the picture's size when it is known. */
export function smallPictureQuestion(width: number | null, height: number | null): string {
  const size = width && height ? `This picture is only ${width} × ${height} pixels. ` : "This picture is small. ";
  return `${size}It may be a thumbnail, or a copy a messaging app made smaller. Keep it, or delete it?`;
}

export function SmallPictureIssue({ photo, width, height, onChanged }: { photo: PhotoSummary; width: number | null; height: number | null; onChanged: () => void }) {
  const { notify, fail } = useNotices();
  const [busy, setBusy] = useState(false);

  const run = async (what: "keep" | "delete") => {
    if (busy) {
      notify("Still saving the last answer; one moment.", "info");
      return;
    }
    setBusy(true);
    try {
      if (what === "keep") {
        const r = await call("copies/set_small_pictures_kept", { photo_ids: [photo.photo_id] });
        if (r.failed.length) notify("Nothing to answer any more: this picture was already settled.", "info");
        else notify("Kept the picture. It will not be asked about again.", "done", undefined, { final: "give it a Red X to delete it later." });
      } else {
        const undo = await sendToDeleteVault([photo]);
        notify("Moved the picture to the delete vault.", "done", {
          label: "Undo",
          run: () => undo().then(() => {
            onChanged();
            return "Undone: the picture is back.";
          }),
        });
      }
      onChanged();
    } catch (e) {
      fail(e, what === "keep" ? "Keeping the picture" : "Deleting the picture");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="sim-issue">
      <span className="muted">{smallPictureQuestion(width, height)}</span>
      <div className="sim-issue-buttons">
        <button className="btn primary" onClick={() => void run("keep")}>
          Keep it
        </button>
        <button className="btn" onClick={() => void run("delete")}>
          Delete it
        </button>
      </div>
    </div>
  );
}
