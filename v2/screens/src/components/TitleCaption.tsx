/**
 * A photo's title and caption (CC-071), quick as tags (Picasa's way):
 * - TitleFields: the top of the details panel. Click and type; Enter keeps it, Esc puts it back. With
 *   several photos chosen, what is typed goes on all of them; "Different titles" when they differ.
 * - TitleDialog: right-click › Title & caption… (key I), for one photo or many.
 * Both save through ratings.set_photo_text (one Undo step); the text is written into the files as
 * XMP-dc:Title and IPTC Object Name (the caption as the description), like tags, by the write job.
 */
import { Type } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { call } from "../api/client";
import { useNotices } from "../state/notices";
import { photoStore, usePhotoStoreVersion } from "../state/photoStore";
import { reasonsWords } from "../state/failureWords";
import { Modal } from "./Dialogs";

export type TextField = "title" | "caption";
const WORDS: Record<TextField, { one: string; many: string; most: number }> = {
  title: { one: "title", many: "titles", most: 200 },
  caption: { one: "caption", many: "captions", most: 2000 },
};

/** The text the photos share, or `different` when they differ ("" when none has one). */
export function sharedText(ids: number[], field: TextField): { text: string; different: boolean } {
  const values = new Set(ids.map((id) => photoStore.get(id)?.[field] ?? ""));
  if (values.size > 1) return { text: "", different: true };
  return { text: [...values][0] ?? "", different: false };
}

/** Save a title, a caption or both on these photos: one engine call, a notice with Undo. */
export function useSaveText(onChanged: (ids: number[]) => void) {
  const { notify, fail } = useNotices();
  return async (ids: number[], values: { title?: string; caption?: string }): Promise<boolean> => {
    if (!ids.length) {
      notify("Choose a photo first: click one in the grid.", "info");
      return false;
    }
    const fields = (Object.keys(values) as TextField[]).filter((f) => values[f] !== undefined);
    if (!fields.length) return true;
    for (const f of fields) {
      if ((values[f] ?? "").trim().length > WORDS[f].most) {
        notify(`A ${WORDS[f].one} can be at most ${WORDS[f].most.toLocaleString()} letters long.`, "warn");
        return false;
      }
    }
    try {
      const r = await call("ratings/set_photo_text", { photo_ids: ids, ...values });
      const failed = new Set(r.failed.map((f) => f.id));
      const ok = ids.filter((id) => !failed.has(id));
      photoStore.patch(ok, (p) => ({ ...p, ...Object.fromEntries(fields.map((f) => [f, (values[f] ?? "").trim() || null])) }));
      onChanged(ids);
      const what = fields.map((f) => WORDS[f].one).join(" and ");
      const cleared = fields.every((f) => !(values[f] ?? "").trim());
      const who = ids.length === 1 ? "the photo" : `${ok.length} photo${ok.length === 1 ? "" : "s"}`;
      const words = `${what.replace(/^./, (c) => c.toUpperCase())} ${cleared ? "cleared on" : "set on"} ${who}.${r.failed.length ? ` ${r.failed.length} could not be changed: ${reasonsWords(r.failed)}.` : ""}`;
      notify(words, r.failed.length ? "warn" : "done", r.changed ? {
        label: "Undo",
        run: () =>
          void call("ratings/undo_last_apply", {}).then(
            () => onChanged(ids), // the photos load again, with their old text
            (e) => fail(e, "Undo"),
          ),
      } : undefined);
      return true;
    } catch (e) {
      fail(e, "Title and caption");
      return false;
    }
  };
}

/** One line of text that is edited in place: click, type, Enter keeps it, Esc puts it back. */
function InPlace({ field, ids, onChanged, multiline = false }: { field: TextField; ids: number[]; onChanged: (ids: number[]) => void; multiline?: boolean }) {
  usePhotoStoreVersion();
  const save = useSaveText(onChanged);
  const shared = sharedText(ids, field);
  const [text, setText] = useState(shared.text);
  const [editing, setEditing] = useState(false);
  const key = ids.join(",");
  useEffect(() => {
    if (!editing) setText(shared.text);
  }, [shared.text, editing, key]);
  useEffect(() => setEditing(false), [key]);
  const words = WORDS[field];
  const placeholder = shared.different
    ? `Different ${words.many}: type to give all ${ids.length} the same ${words.one}`
    : field === "title"
      ? ids.length > 1 ? `Add a title to all ${ids.length}` : "Add a title"
      : ids.length > 1 ? `Add a caption to all ${ids.length}` : "Add a caption";
  const keep = async () => {
    setEditing(false);
    if (text.trim() === shared.text.trim() && !shared.different) return;
    if (shared.different && !text.trim()) return; // nothing typed: each keeps its own
    if (!(await save(ids, { [field]: text }))) setText(shared.text);
  };
  const common = {
    className: `input text-in-place ${field}${shared.different && !editing ? " different" : ""}`,
    "aria-label": field === "title" ? "Title" : "Caption",
    placeholder,
    value: text,
    title: field === "title" ? "The photo's title. Click and type; Enter keeps it, Esc puts it back." : "The photo's caption. Click and type; Enter keeps it (Shift+Enter for a new line), Esc puts it back.",
    onFocus: () => setEditing(true),
    onBlur: () => void keep(),
    onChange: (e: { target: { value: string } }) => setText(e.target.value),
    onKeyDown: (e: React.KeyboardEvent<HTMLInputElement | HTMLTextAreaElement>) => {
      e.stopPropagation();
      if (e.key === "Enter" && !(multiline && e.shiftKey)) {
        e.preventDefault();
        (e.target as HTMLElement).blur();
      } else if (e.key === "Escape") {
        e.preventDefault();
        setText(shared.text);
        setEditing(false);
        // blur without saving: the text is already put back
        const el = e.target as HTMLInputElement;
        setTimeout(() => el.blur(), 0);
      }
    },
  };
  return multiline ? <textarea rows={text.length > 60 ? 3 : 1} {...common} /> : <input {...common} />;
}

/** The details panel's title and caption, at the top of the panel. */
export function TitleFields({ ids, onChanged }: { ids: number[]; onChanged: (ids: number[]) => void }) {
  return (
    <section className="title-fields" aria-label="Title and caption">
      <InPlace field="title" ids={ids} onChanged={onChanged} />
      <InPlace field="caption" ids={ids} onChanged={onChanged} multiline />
    </section>
  );
}

/** Right-click › Title & caption… (I): both fields for every chosen photo. */
export function TitleDialog({ ids, onClose, onDone }: { ids: number[]; onClose: () => void; onDone: (ids: number[]) => void }) {
  const save = useSaveText(onDone);
  const [title] = useState(() => sharedText(ids, "title"));
  const [caption] = useState(() => sharedText(ids, "caption"));
  const [t, setT] = useState(title.text);
  const [c, setC] = useState(caption.text);
  const titleRef = useRef<HTMLInputElement>(null);
  useEffect(() => titleRef.current?.focus(), []);
  const n = ids.length;
  const keep = async () => {
    const values: { title?: string; caption?: string } = {};
    if (t !== title.text && !(title.different && !t.trim())) values.title = t;
    if (c !== caption.text && !(caption.different && !c.trim())) values.caption = c;
    if (!Object.keys(values).length) return onClose();
    if (await save(ids, values)) onClose();
  };
  const stop = (e: React.KeyboardEvent) => {
    e.stopPropagation();
    if (e.key === "Escape") onClose();
  };
  return (
    <Modal
      title="Title and caption"
      onClose={onClose}
      className="title-dialog"
      foot={
        <>
          <button className="btn ghost" onClick={onClose}>
            Cancel
          </button>
          <button className="btn primary" onClick={() => void keep()}>
            <Type size={15} aria-hidden="true" /> {n === 1 ? "Save" : `Save for ${n} photos`}
          </button>
        </>
      }
    >
      <p className="muted">
        {n === 1 ? "The title and caption go with the photo and into its file." : `What you type goes on all ${n} photos and into their files. A box you leave alone stays as it is on each photo.`}
      </p>
      <label className="field-label" htmlFor="title-dialog-title">
        Title
      </label>
      <input
        id="title-dialog-title"
        ref={titleRef}
        className="input wide big-input"
        placeholder={title.different ? `Different titles: type to give all ${n} the same title` : "Such as Grandma's 80th birthday"}
        value={t}
        onChange={(e) => setT(e.target.value)}
        onKeyDown={(e) => {
          stop(e);
          if (e.key === "Enter") void keep();
        }}
      />
      <label className="field-label" htmlFor="title-dialog-caption">
        Caption
      </label>
      <textarea
        id="title-dialog-caption"
        className="input wide big-input"
        rows={4}
        placeholder={caption.different ? `Different captions: type to give all ${n} the same caption` : "What is happening, who is there"}
        value={c}
        onChange={(e) => setC(e.target.value)}
        onKeyDown={(e) => {
          stop(e);
          if (e.key === "Enter" && !e.shiftKey) {
            e.preventDefault();
            void keep();
          }
        }}
      />
      <p className="muted small">Enter saves; Shift+Enter starts a new line in the caption; Esc closes without saving.</p>
    </Modal>
  );
}
