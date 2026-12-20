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

/** Read a value from the engine, and again when a setting changes anywhere; `save` sends a change and keeps the
 * answer. Errors are told in plain words. */
export function useSetting<T>(load: () => Promise<T>, what: string): {
  value: T | null;
  save: (send: () => Promise<T>, doing?: string) => Promise<boolean>;
  reload: () => void;
} {
  const { fail } = useNotices();
  const [value, setValue] = useState<T | null>(null);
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
  const save = useCallback(
    async (send: () => Promise<T>, doing = "Saving the setting") => {
      saves.current++;
      try {
        setValue(await send());
        saves.current++;
        return true;
      } catch (e) {
        fail(e, doing);
        return false;
      }
    },
    [fail],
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
