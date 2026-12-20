/**
 * The Issues box's "Edited on the iPhone and here" (CC-058): the photo was edited again on the iPhone
 * after its crop, straighten or turn was changed here. The engine changed nothing; the box asks its
 * plain question and offers both answers. "Use the iPhone's" puts the iPhone's edits in place of yours
 * for that kind (the rest of your edits stay); "Keep mine" leaves your edits and is not asked again for
 * this iPhone edit.
 */
import { useEffect, useState } from "react";
import { call } from "../api/client";
import type { IPhoneAnswer } from "../api/types";
import { useNotices } from "../state/notices";

export const IPHONE_FALLBACK_QUESTION = "This photo was edited on the iPhone after you changed it here. Use the iPhone's edits, or keep yours?";

export function IPhoneIssue({ photoId, onChanged }: { photoId: number; onChanged: () => void }) {
  const { notify, fail } = useNotices();
  const [question, setQuestion] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let live = true;
    setQuestion(null);
    call("edits/get_edits", { photo_id: photoId })
      .then((e) => live && setQuestion(e.iphone?.question ?? null))
      .catch(() => live && setQuestion(null));
    return () => {
      live = false;
    };
  }, [photoId]);

  const answer = async (use: IPhoneAnswer) => {
    if (busy) {
      notify("Still saving the last answer; one moment.", "info");
      return;
    }
    setBusy(true);
    try {
      const r = await call("edits/set_iphone_edits_choice", { photo_ids: [photoId], use });
      if (r.failed.length) {
        notify("Nothing to choose any more: this photo's iPhone edits were already settled.", "info");
      } else {
        notify(use === "iphone" ? "Using the iPhone's edits; your other edits stay." : "Kept your edits; the iPhone's will not be asked about again.", "done", undefined, { final: "open the photo in Edit to change its edits." });
      }
      onChanged();
    } catch (e) {
      fail(e, "Choosing the edits");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="sim-issue">
      <span className="muted">{question ?? IPHONE_FALLBACK_QUESTION}</span>
      <div className="sim-issue-buttons">
        <button className="btn primary" onClick={() => void answer("iphone")}>
          Use the iPhone's
        </button>
        <button className="btn" onClick={() => void answer("mine")}>
          Keep mine
        </button>
      </div>
    </div>
  );
}
