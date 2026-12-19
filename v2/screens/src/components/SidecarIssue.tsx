/**
 * "The photo and its notes file disagree" (CC-074), inside the Issues box: what disagrees, with both values
 * ("Date taken: the photo says 6 January 2007, the notes file beside it says 1 January 1957"), and a choice
 * per detail: Keep the photo's, or Keep the notes file's; with several details, one choice for all of them too.
 * Choosing settles it at once (merge.set_sidecar_choice), with Undo; once every detail is settled the
 * issue is gone. The notes file is explained once in plain words. Nothing is read from or written to the disk
 * here: the values are the ones read at import; a value taken from the notes file is written into the photo's
 * file later by the write job.
 */
import { useEffect, useState } from "react";
import { call } from "../api/client";
import type { SidecarConflict, SidecarKeep } from "../api/types";
import { useNotices } from "../state/notices";
import { showValue } from "../similar/words";

/** "the photo says …" words for one value: dates in words, stars as stars; Blank for nothing. */
export function sidecarValueWords(field: string, value: string | null): string {
  return showValue(field, value) ?? "nothing";
}

const NOTES_WORDS =
  "A notes file is the small .xmp file beside the photo, with the same name. Other programs (such as Mylio, Lightroom or Picasa) keep a photo's date, caption, stars and tags there.";

export function SidecarIssue({ photoId, onChanged }: { photoId: number; onChanged: () => void }) {
  const { notify, fail } = useNotices();
  const [conflict, setConflict] = useState<SidecarConflict | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [version, setVersion] = useState(0);

  useEffect(() => {
    let live = true;
    setConflict(null);
    setError(null);
    call("merge/get_sidecar_conflict", { photo_id: photoId })
      .then((c) => live && setConflict(c))
      .catch((e) => live && setError(e?.plain ?? String(e)));
    return () => {
      live = false;
    };
  }, [photoId, version]);

  const settle = async (keep: Record<string, SidecarKeep>, words: string) => {
    try {
      const r = await call("merge/set_sidecar_choice", { photo_id: photoId, keep });
      notify(r.left.length ? `${words} ${r.left.length} more to choose.` : `${words} The photo and its notes file agree now.`, "done", {
        label: "Undo",
        run: () =>
          void call("merge/undo_merge", { merge_id: r.merge_id }).then(
            () => {
              setVersion((v) => v + 1);
              onChanged();
            },
            (e) => fail(e, "Undo"),
          ),
      });
      setVersion((v) => v + 1);
      onChanged();
    } catch (e) {
      fail(e, "Settling the notes file");
    }
  };

  if (error) return <div className="issues-why">What the notes file says could not be read: {error}</div>;
  if (!conflict) return <div className="issues-why">Reading what differs…</div>;
  const fields = conflict.fields;
  const name = conflict.notes_file ? ` (${conflict.notes_file})` : "";
  if (!fields.length) {
    return (
      <div className="sidecar-issue">
        <div className="issues-why">Nothing differs any more: the photo and its notes file{name} agree now.</div>
        <button className="btn primary wide" onClick={() => void settle({}, "Issue cleared.")}>
          Clear this issue
        </button>
      </div>
    );
  }
  const all = (which: SidecarKeep) => Object.fromEntries(fields.map((f) => [f.field, which]));
  return (
    <div className="sidecar-issue">
      <div className="issues-why sidecar-explain">{NOTES_WORDS}</div>
      <ul className="sidecar-fields">
        {fields.map((f) => (
          <li key={f.field} className="sidecar-field">
            <div className="sidecar-label">{f.label}</div>
            <div className="sidecar-values">
              <div>
                The photo says <strong>{sidecarValueWords(f.field, f.photo_value)}</strong>
              </div>
              <div>
                The notes file{name} says <strong>{sidecarValueWords(f.field, f.notes_value)}</strong>
              </div>
            </div>
            <div className="row-gap">
              <button className="btn" onClick={() => void settle({ [f.field]: "photo" }, `Kept the photo's ${f.label.toLowerCase()}.`)}>
                Keep the photo's
              </button>
              <button className="btn" onClick={() => void settle({ [f.field]: "notes_file" }, `Took the ${f.label.toLowerCase()} from the notes file.`)}>
                Keep the notes file's
              </button>
            </div>
          </li>
        ))}
      </ul>
      {fields.length > 1 && (
        <div className="row-gap sidecar-all">
          <button className="btn primary" onClick={() => void settle(all("photo"), `Kept the photo's ${fields.length} details.`)}>
            Keep the photo's for all {fields.length}
          </button>
          <button className="btn" onClick={() => void settle(all("notes_file"), `Took ${fields.length} details from the notes file.`)}>
            Keep the notes file's for all
          </button>
        </div>
      )}
    </div>
  );
}
