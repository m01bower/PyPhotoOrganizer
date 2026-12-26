/** Small building blocks the Settings pages share: a titled section, a labelled row, a switch row. */
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { Switch } from "../components/Switch";
import { useLibraryVersion } from "../state/changes";
import { useNotices } from "../state/notices";

export function Page({ title, note, children }: { title: string; note?: ReactNode; children: ReactNode }) {
  return (
    <div className="st-pad st-doc">
      <section className="st-section">
        <h2 className="st-h">{title}</h2>
        {note && <p className="st-note">{note}</p>}
      </section>
      {children}
    </div>
  );
}

export function Section({ title, note, children }: { title: string; note?: ReactNode; children: ReactNode }) {
  return (
    <section className="st-section" aria-label={title}>
      <h3 className="st-h">{title}</h3>
      {note && <p className="st-note">{note}</p>}
      <div className="st-section-body">{children}</div>
    </section>
  );
}

/** A setting: its name and note on the left, its control on the right. */
export function Row({ label, note, children }: { label: ReactNode; note?: ReactNode; children: ReactNode }) {
  return (
    <div className="st-row-line">
      <div className="st-row-words">
        <span className="st-row-label">{label}</span>
        {note && <span className="st-note">{note}</span>}
      </div>
      <div className="st-row-control">{children}</div>
    </div>
  );
}

/** A switch with its words on the left and the switch on the right, as the boards draw it. */
export function SwitchLine({ on, label, note, onToggle }: { on: boolean; label: string; note?: ReactNode; onToggle: () => void }) {
  return <Switch className="st-switch" on={on} label={label} note={note} onToggle={onToggle} />;
}

export function Radios<T extends string | number>({ name, value, options, onPick, label }: {
  name: string;
  value: T | null;
  options: [T, ReactNode][];
  onPick: (v: T) => void;
  label: string;
}) {
  return (
    <div className="st-radios" role="radiogroup" aria-label={label}>
      {options.map(([v, words]) => (
        <label key={String(v)} className="check-line">
          <input type="radio" name={name} checked={value === v} onChange={() => onPick(v)} /> {words}
        </label>
      ))}
    </div>
  );
}

/**
 * How a setting's change is put in the app's undo history (CC-102, owner 26 Dec 2026: Ctrl+Z skipped a change of
 * "Shots taken within" and took back the change before it). The hook compares the value before and after each
 * save; each part that changed and has a name here becomes one Undo step: "Shots taken within 20 minutes → 10
 * minutes", asked first wherever Ctrl+Z is pressed. restore sends the old values back.
 */
export interface SettingUndo<T> {
  /** The part's name as the page shows it; a part with no name is not described (and not undone alone). For a
   * value that is not an object, the key is "". */
  name: (key: string) => string | undefined;
  /** A value in words: "10 minutes", "on". */
  words?: (key: string, value: unknown) => string;
  /** Send these old values back; resolves to the setting as it is then. */
  restore: (old: Partial<T> | T, keys: string[]) => Promise<T>;
}

function isObject(v: unknown): v is Record<string, unknown> {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

/** The parts of a setting that changed, by key ("" for a plain value). */
export function changedParts(before: unknown, after: unknown): string[] {
  if (isObject(before) && isObject(after)) {
    return [...new Set([...Object.keys(before), ...Object.keys(after)])].filter((k) => JSON.stringify(before[k]) !== JSON.stringify(after[k]));
  }
  return JSON.stringify(before) === JSON.stringify(after) ? [] : [""];
}

/** The standard words for a value: on/off, lists joined, numbers as they are. */
export function plainValue(v: unknown): string {
  if (v === true) return "on";
  if (v === false) return "off";
  if (v === null || v === undefined || v === "") return "none";
  if (Array.isArray(v)) return v.length ? v.join(", ") : "none";
  return String(v);
}

type Notify = ReturnType<typeof useNotices>["notify"];

/** Say a setting's change and put it in the undo history, when a named part of it changed (CC-102). `kept` gets
 * the setting as it is after the undo. */
export function offerSettingUndo<T>(notify: Notify, u: SettingUndo<T>, before: T, after: T, kept: (v: T) => void): boolean {
  const keys = changedParts(before, after).filter((k) => u.name(k));
  if (!keys.length) return false;
  const say = (k: string, v: unknown) => (u.words ? u.words(k, v) : plainValue(v));
  const part = (k: string) => (k === "" ? before : (before as Record<string, unknown>)[k]);
  const now = (k: string) => (k === "" ? after : (after as Record<string, unknown>)[k]);
  const changeText = keys.map((k) => `${u.name(k)}: now ${say(k, now(k))} (was ${say(k, part(k))})`).join("; ");
  const undoText = keys.map((k) => `${u.name(k)} ${say(k, now(k))} → ${say(k, part(k))}`).join("; ");
  const old = keys[0] === "" ? before : (Object.fromEntries(keys.map((k) => [k, part(k)])) as Partial<T>);
  notify(`${changeText}.`, "done", {
    label: "Undo",
    run: async () => {
      kept(await u.restore(old, keys));
      return `${keys.map((k) => `${u.name(k)} is back to ${say(k, part(k))}`).join("; ")}.`;
    },
  }, { askFirst: true, undoText });
  return true;
}

/** Read a value from the engine, and again when a setting changes anywhere; `save` sends a change and keeps the
 * answer. Errors are told in plain words. With `undo`, each change is a step in the app's undo history (CC-102). */
export function useSetting<T>(load: () => Promise<T>, what: string, undo?: SettingUndo<T>): {
  value: T | null;
  save: (send: () => Promise<T>, doing?: string) => Promise<boolean>;
  reload: () => void;
} {
  const { fail, notify } = useNotices();
  const [value, setValue] = useState<T | null>(null);
  const current = useRef<T | null>(null);
  current.current = value;
  const undoRef = useRef(undo);
  undoRef.current = undo;
  /** Counts the saves: what was read before one was sent is older than its answer. */
  const saves = useRef(0);
  const reload = useCallback(() => {
    const before = saves.current;
    load()
      .then((v) => before === saves.current && setValue(v))
      .catch((e) => fail(e, what));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [fail, what]);
  const version = useLibraryVersion("settings");
  useEffect(reload, [reload, version]);
  const keep = useCallback((v: T) => {
    current.current = v;
    setValue(v);
  }, []);
  const save = useCallback(
    async (send: () => Promise<T>, doing = "Saving the setting") => {
      const before = current.current;
      saves.current++;
      try {
        const after = await send();
        keep(after);
        saves.current++;
        const u = undoRef.current;
        if (u && before !== null) {
          offerSettingUndo(notify, u, before, after, (v) => {
            saves.current++;
            keep(v);
            saves.current++;
          });
        }
        return true;
      } catch (e) {
        fail(e, doing);
        return false;
      }
    },
    [fail, notify, keep],
  );
  return { value, save, reload };
}

/** A list typed as words separated by commas or spaces: ".jpg, .png". */
export function listWords(list: string[]): string {
  return list.join(", ");
}

export function parseList(text: string): string[] {
  return text
    .split(/[,\n]+/)
    .map((x) => x.trim())
    .filter(Boolean);
}

/** A text box that saves when it loses focus or on Enter, and only when it changed. */
export function SaveOnBlur({ value, onSave, label, wide, type = "text" }: {
  value: string;
  onSave: (v: string) => void;
  label: string;
  wide?: boolean;
  type?: "text" | "number";
}) {
  const [text, setText] = useState(value);
  const box = useRef<HTMLInputElement>(null);
  // A value changed elsewhere shows here too, but never over what is being typed.
  useEffect(() => {
    if (document.activeElement !== box.current) setText(value);
  }, [value]);
  const done = () => {
    if (text.trim() !== value) onSave(text.trim());
  };
  return (
    <input
      ref={box}
      className={`input${wide ? " st-wide" : " st-small"}`}
      aria-label={label}
      type={type}
      value={text}
      onChange={(e) => setText(e.target.value)}
      onBlur={done}
      onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
    />
  );
}
