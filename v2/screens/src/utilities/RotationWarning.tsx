/**
 * The warning before Apply rotations runs (CC-079): what happens, and that Export is the better way to send
 * turned or straightened photos to a frame or a website. Continue starts it; Cancel leaves everything as it is.
 */
import { AlertTriangle } from "lucide-react";
import { useEffect, useState } from "react";
import { call } from "../api/client";
import type { RotationPreview } from "../api/types";
import { Modal } from "../components/Dialogs";
import type { Options } from "./panes";

export const STRAIGHTENED_WORDS =
  "These photos will be redrawn level. The corners are cut a little, the picture is saved again, and a new copy goes in the vault (the original is kept in revisions). Copies of this photo that arrive later may no longer be recognised as the same picture.";

export function RotationWarning({ options, onContinue, onCancel }: { options: Options; onContinue: () => void; onCancel: () => void }) {
  const kinds = ((options.kinds as string[] | undefined) ?? ["quarter_turns", "straighten"]) as ("quarter_turns" | "straighten")[];
  const [preview, setPreview] = useState<RotationPreview | null>(null);
  useEffect(() => {
    let live = true;
    call("edits/preview_apply_rotations", { kinds, photo_ids: (options.photo_ids as number[] | undefined) ?? null })
      .then((p) => live && setPreview(p))
      .catch(() => undefined);
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const straightens = kinds.includes("straighten") && (preview == null || preview.straightens > 0);
  return (
    <Modal
      title="Before Apply rotations"
      onClose={onCancel}
      className="ut-warning-dialog"
      foot={
        <>
          <span className="spacer" />
          <button className="btn cl-big" onClick={onCancel}>
            Cancel
          </button>
          <button className="btn primary cl-big" onClick={onContinue}>
            Continue
          </button>
        </>
      }
    >
      <div className="ut-warning-body">
        <p className="ut-warning-line">
          <AlertTriangle size={20} aria-hidden /> <strong>WARNING:</strong> Most people never need this.
        </p>
        <p>
          Apply rotations makes a new copy of each photo with its turn drawn into the picture. The picture is saved again, which can lose a little
          quality. Your original is kept in revisions.
          {preview && ` ${preview.files.toLocaleString()} photo${preview.files === 1 ? "" : "s"} would get a new copy.`}
        </p>
        {straightens && <p>{STRAIGHTENED_WORDS}</p>}
        <p>
          <strong>To send turned or straightened photos to a photo frame or a website, use Export instead.</strong> Export draws the turn and the
          straightening into the copy it makes, and leaves your photos as they are.
        </p>
      </div>
    </Modal>
  );
}
