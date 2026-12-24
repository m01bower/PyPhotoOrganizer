/**
 * Tag… (right-click › Tag…, for one photo or many): add one or more tags to every chosen photo, in one step
 * with Undo. Type a tag and press Enter, or pick one of the tags already used (shown as you type); a tag in
 * a branch is written with › or > between its levels ("Trips › Italy"). The tags travel with the files
 * (the write job writes them as keywords).
 */
import { Tag, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { call } from "../api/client";
import type { TagCount } from "../api/types";
import { useNotices } from "../state/notices";
import { reasonsWords } from "../state/failureWords";
import { Modal } from "./Dialogs";
import { MicButton } from "../voice/MicButton";

/** "Trips › Italy" or "Trips > Italy" typed: the tag path "Trips|Italy". */
export function tagPathOf(text: string): string {
  return text
    .split(/[›>|]/)
    .map((x) => x.trim())
    .filter(Boolean)
    .join("|");
}

export const tagShown = (path: string) => path.split("|").join(" › ");

/** A field that collects tags: type and press Enter, or click a tag already used. */
export function TagField({ chosen, onChange, autoFocus = false }: { chosen: string[]; onChange: (tags: string[]) => void; autoFocus?: boolean }) {
  const [text, setText] = useState("");
  const [found, setFound] = useState<TagCount[]>([]);
  const box = useRef<HTMLInputElement>(null);
  useEffect(() => {
    let live = true;
    const words = text.trim();
    const t = setTimeout(() => {
      const ask = words
        ? call("ratings/find_tags", { text: words.split(/[›>|]/).pop()!.trim() || words, match: "name", page_size: 12 })
        : call("ratings/list_tags", { page_size: 12 });
      ask.then((p) => live && setFound(p.items)).catch(() => live && setFound([]));
    }, 120);
    return () => {
      live = false;
      clearTimeout(t);
    };
  }, [text]);
  const add = (path: string) => {
    if (!path) return;
    if (!chosen.includes(path)) onChange([...chosen, path]);
    setText("");
  };
  return (
    <div className="tag-field">
      <div className="chips">
        {chosen.map((t) => (
          <span key={t} className="chip">
            {tagShown(t)}
            <button className="chip-x" aria-label={`Leave out ${tagShown(t)}`} onClick={() => onChange(chosen.filter((x) => x !== t))}>
              <X size={12} aria-hidden="true" />
            </button>
          </span>
        ))}
      </div>
      <div className="mic-row">
      <input
        ref={box}
        className="input wide tag-field-input"
        autoFocus={autoFocus}
        aria-label="Tag to add"
        placeholder="Type a tag, such as Family or Trips › Italy, then press Enter"
        value={text}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          e.stopPropagation();
          if (e.key === "Enter") add(tagPathOf(text));
        }}
      />
      <MicButton box={box} value={text} onChange={setText} what="tag" />
      </div>
      {found.length > 0 && (
        <div className="tag-field-found" role="group" aria-label="Tags already used">
          {found.map((t) => (
            <button key={t.tag_path} className={`pill${chosen.includes(t.tag_path) ? " on" : ""}`} onClick={() => add(t.tag_path)} title={tagShown(t.tag_path)}>
              {tagShown(t.tag_path)} <span className="count">{t.count.toLocaleString()}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

/** Tag… for the chosen photos. `onDone` runs after the tags are added and after Undo. */
export function TagDialog({ ids, onClose, onDone }: { ids: number[]; onClose: () => void; onDone: (ids: number[]) => void }) {
  const { notify, fail } = useNotices();
  const [tags, setTags] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const words = ids.length === 1 ? "this photo" : `these ${ids.length.toLocaleString()} photos`;
  const apply = async () => {
    if (!ids.length) return notify("Choose photos first: click one, or Ctrl+A for all. Then right-click › Tag….");
    if (!tags.length) return notify("Type a tag first and press Enter, or click one of the tags shown.");
    if (busy) return;
    setBusy(true);
    try {
      const r = await call("ratings/add_tags", { photo_ids: ids, tag_paths: tags });
      const what = tags.length === 1 ? `the tag ${tagShown(tags[0])}` : `${tags.length} tags`;
      const failed = r.failed.length ? ` ${r.failed.length.toLocaleString()} could not be tagged: ${reasonsWords(r.failed)}` : "";
      notify(
        r.changed ? `Added ${what} to ${r.changed.toLocaleString()} photo${r.changed === 1 ? "" : "s"}.${failed}` : `Every chosen photo has ${what} already.${failed}`,
        r.failed.length ? "warn" : "done",
        r.changed ? { label: "Undo", run: () => call("ratings/undo_last_apply", { photo_ids: ids }).then(() => onDone(ids)) } : undefined,
      );
      onDone(ids);
      onClose();
    } catch (e) {
      fail(e, "Tag");
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal
      title="Tag"
      onClose={onClose}
      className="tag-dialog"
      foot={
        <>
          <button className="btn ghost" onClick={onClose}>
            Cancel
          </button>
          <button className="btn primary" onClick={() => void apply()}>
            <Tag size={15} aria-hidden="true" /> {tags.length > 1 ? `Add ${tags.length} tags` : "Add tag"}
          </button>
        </>
      }
    >
      <p>Add tags to {words}. The tags go into the files too, as keywords.</p>
      <TagField chosen={tags} onChange={setTags} autoFocus />
    </Modal>
  );
}
