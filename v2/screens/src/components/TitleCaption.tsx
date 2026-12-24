/**
 * A photo's title and caption (CC-071), quick as tags (Picasa's way):
 * - TitleFields: under the photo in the details panel (CC-073). Enter in a grid puts the cursor in the Title;
 *   type, Enter keeps it, Esc puts it back. With several photos chosen, what is typed goes on all of them;
 *   when some already have one, it says so ("3 of 10 already have a title") and asks before replacing them
 *   (Replace all, or only the photos without one).
 * - TitleDialog: where there is no right panel (the map's strip), for one photo or many.
 * Both save through ratings.set_photo_text (one Undo step); the write job writes the title into the files as
 * XMP-dc:Title (the master), IPTC Object Name and Windows' XPTitle (the caption as the description), CC-073.
 */
import { Type } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { call } from "../api/client";
import { useNotices } from "../state/notices";
import { photoStore, usePhotoStoreVersion } from "../state/photoStore";
import { reasonsWords } from "../state/failureWords";
import { Modal } from "./Dialogs";
import { MicButton } from "../voice/MicButton";

/** How many of these photos have a value already (and how many of them differ from `text`). */
export function haveText(ids: number[], field: TextField, text = ""): { have: number; differ: number } {
  let have = 0;
  let differ = 0;
  for (const id of ids) {
    const v = (photoStore.get(id)?.[field] ?? "").trim();
    if (!v) continue;
    have++;
    if (v !== text.trim()) differ++;
  }
  return { have, differ };
}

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
        run: () => call("ratings/undo_last_apply", { photo_ids: ids }).then(() => onChanged(ids)), // the photos load again, with their old text
      } : undefined);
      return true;
    } catch (e) {
      fail(e, "Title and caption");
      return false;
    }
  };
}

/** One line of text that is edited in place: click, type, Enter keeps it, Esc puts it back. `focusToken`: not 0
 * puts the cursor in it once (Enter in a grid, CC-073) and says so with `onFocused`. With several photos, replacing a value some of them
 * already have is asked first. */
function InPlace({ field, ids, onChanged, multiline = false, focusToken = 0, onFocused }: { field: TextField; ids: number[]; onChanged: (ids: number[]) => void; multiline?: boolean; focusToken?: number; onFocused?: () => void }) {
  usePhotoStoreVersion();
  const save = useSaveText(onChanged);
  const shared = sharedText(ids, field);
  const [text, setText] = useState(shared.text);
  const [editing, setEditing] = useState(false);
  /** Several photos, some with a value already: replace theirs too, or only fill the empty ones? */
  const [asking, setAsking] = useState<{ value: string; have: number } | null>(null);
  const ref = useRef<HTMLInputElement & HTMLTextAreaElement>(null);
  useEffect(() => {
    if (!editing) setText(shared.text);
  }, [shared.text, editing]);
  useEffect(() => {
    if (!focusToken || !ref.current) return;
    const el = ref.current;
    el.focus();
    el.setSelectionRange?.(el.value.length, el.value.length);
    onFocused?.();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focusToken]);
  // The box goes away while a text is being typed (the photo left the view, the panel was hidden) and no blur
  // was heard: what was typed is kept, on the photos it was typed for.
  const leave = useRef<() => void>(() => undefined);
  leave.current = () => {
    if (!editing || text.trim() === shared.text.trim()) return;
    if (ids.length > 1 && haveText(ids, field, text).differ > 0) return; // replacing several needs its question
    void save(ids, { [field]: text });
  };
  useEffect(() => () => leave.current(), []);
  const words = WORDS[field];
  const n = ids.length;
  const { have } = haveText(ids, field);
  const placeholder = shared.different
    ? `Different ${words.many}: type to give all ${n} the same ${words.one}`
    : field === "title"
      ? n > 1 ? `Add a title to all ${n}` : "Add a title"
      : n > 1 ? `Add a caption to all ${n}` : "Add a caption";
  const keep = async () => {
    setEditing(false);
    if (text.trim() === shared.text.trim() && !shared.different) return;
    if (shared.different && !text.trim()) return; // nothing typed: each keeps its own
    if (n > 1 && text.trim()) {
      const { differ } = haveText(ids, field, text);
      if (differ > 0) return setAsking({ value: text, have: differ });
    }
    if (!(await save(ids, { [field]: text }))) setText(shared.text);
  };
  const answer = async (how: "all" | "empty" | "cancel") => {
    const a = asking;
    setAsking(null);
    if (!a || how === "cancel") return setText(shared.text);
    const to = how === "all" ? ids : ids.filter((id) => !(photoStore.get(id)?.[field] ?? "").trim());
    if (!to.length) return setText(shared.text);
    if (!(await save(to, { [field]: a.value }))) setText(shared.text);
  };
  const common = {
    ref,
    className: `input text-in-place ${field}${shared.different && !editing ? " different" : ""}`,
    "aria-label": field === "title" ? "Title" : "Caption",
    placeholder,
    value: text,
    title: field === "title" ? "The photo's title. Click and type (or press Enter in the grid); Enter keeps it, Esc puts it back." : "The photo's caption. Click and type; Enter keeps it (Shift+Enter for a new line), Esc puts it back.",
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
  return (
    <>
      {n > 1 && have > 0 && (
        <div className="text-have muted small">
          {have === n ? `All ${n} have a ${words.one}` : `${have} of ${n} already have a ${words.one}`}
        </div>
      )}
      <div className="mic-row">
        {multiline ? <textarea rows={text.length > 60 ? 3 : 1} {...common} /> : <input {...common} />}
        <MicButton box={ref} value={text} onChange={setText} sentence={multiline} what={words.one} />
      </div>
      {asking && (
        <Modal title={field === "title" ? "Replace titles?" : "Replace captions?"} onClose={() => void answer("cancel")} className="replace-dialog"
          foot={
            <>
              <button className="btn ghost" onClick={() => void answer("cancel")}>
                Cancel
              </button>
              {asking.have < n && (
                <button className="btn" onClick={() => void answer("empty")}>
                  Only the {n - haveText(ids, field).have} without a {words.one}
                </button>
              )}
              <button className="btn primary" autoFocus onClick={() => void answer("all")}>
                Replace on all {n}
              </button>
            </>
          }
        >
          <p className="big-text">
            {asking.have} of the {n} photos already {asking.have === 1 ? "has" : "have"} a different {words.one}.
          </p>
          <p>
            Give all {n} the {words.one} “{asking.value.trim()}”? The {words.many} they have now are replaced. Undo takes it back.
          </p>
        </Modal>
      )}
    </>
  );
}

/** The details panel's title and caption, under the photo. `focusToken`: Enter in a grid (CC-073), told once
 * with `onFocused`. The boxes belong to the photos shown (`key`): other photos get boxes of their own, so a
 * text typed for one photo can never be left standing in another's. */
export function TitleFields({ ids, onChanged, focusToken = 0, onFocused }: { ids: number[]; onChanged: (ids: number[]) => void; focusToken?: number; onFocused?: () => void }) {
  const who = ids.join(",");
  return (
    <section className="title-fields" aria-label="Title and caption">
      <InPlace key={`title:${who}`} field="title" ids={ids} onChanged={onChanged} focusToken={focusToken} onFocused={onFocused} />
      <InPlace key={`caption:${who}`} field="caption" ids={ids} onChanged={onChanged} multiline />
    </section>
  );
}

/** The Title and caption window: both fields for every chosen photo (where there is no right panel). */
export function TitleDialog({ ids, onClose, onDone }: { ids: number[]; onClose: () => void; onDone: (ids: number[]) => void }) {
  const save = useSaveText(onDone);
  const [title] = useState(() => sharedText(ids, "title"));
  const [caption] = useState(() => sharedText(ids, "caption"));
  const [t, setT] = useState(title.text);
  const [c, setC] = useState(caption.text);
  const titleRef = useRef<HTMLInputElement>(null);
  const captionRef = useRef<HTMLTextAreaElement>(null);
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
      <div className="mic-row">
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
      <MicButton box={titleRef} value={t} onChange={setT} what="title" />
      </div>
      <label className="field-label" htmlFor="title-dialog-caption">
        Caption
      </label>
      <div className="mic-row">
      <textarea
        ref={captionRef}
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
      <MicButton box={captionRef} value={c} onChange={setC} sentence what="caption" />
      </div>
      <p className="muted small">Enter saves; Shift+Enter starts a new line in the caption; Esc closes without saving.</p>
    </Modal>
  );
}
