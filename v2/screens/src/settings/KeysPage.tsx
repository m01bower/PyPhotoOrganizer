/**
 * Settings › Keys (Spec 7, Help: "Every key can be changed in Settings › Keys"): every key by task;
 * a single-key action has Change… (press the new key) and Standard. The changed keys are kept in
 * the archive (settings.get_key_bindings / set_key_bindings, CC-013) and take effect at once; the
 * standard key keeps working too. Keys made of several (arrows, 1–5) are fixed.
 */
import { useEffect, useState } from "react";
import { call } from "../api/client";
import { CHANGEABLE, KEY_GROUPS, keyWords, type KeyItem } from "../help/keys";
import { useNotices } from "../state/notices";
import { capture } from "./keyBindings";
import { Page, useSetting } from "./parts";

/** Tell Photo Review the keys changed, so they work at once (useSettingsScreens listens). */
export const KEYS_CHANGED = "pyphoto:keys-changed";

/** Keys of the fixed sets, never given to another action. */
const RESERVED = /^([0-5]|Arrow(Up|Down|Left|Right)|Space|Escape|Enter|Delete|F1|\?|Tab|Backspace)$/;

export function KeysPage() {
  const { notify } = useNotices();
  const { value, save } = useSetting<Record<string, string>>(() => call("settings/get_key_bindings", {}), "Reading the keys");
  const [waiting, setWaiting] = useState<KeyItem | null>(null);
  const mine = value ?? {};

  const store = async (next: Record<string, string>, words: string) => {
    if (await save(() => call("settings/set_key_bindings", { bindings: next }), "Changing the key")) {
      window.dispatchEvent(new CustomEvent(KEYS_CHANGED));
      notify(words, "done");
    }
  };

  useEffect(() => {
    capture.on = !!waiting;
    if (!waiting) return;
    const onKey = (e: KeyboardEvent) => {
      e.preventDefault();
      e.stopImmediatePropagation();
      if (e.key === "Escape") return setWaiting(null);
      const k = keyWords(e);
      if (!k) return;
      const item = waiting;
      setWaiting(null);
      if (RESERVED.test(k)) return notify(`${k} belongs to a set of keys that stays as it is (stars, arrows, Space, Esc, Enter, Delete, Help). Choose another key.`, "warn");
      const other = CHANGEABLE.find((i) => i.id !== item.id && (mine[i.id!] ?? i.std)?.toLowerCase() === k.toLowerCase());
      if (other) return notify(`${k} is already the key for ${other.words}. Change that one first, or choose another key.`, "warn");
      if (k.toLowerCase() === item.std?.toLowerCase()) {
        const { [item.id!]: _gone, ...rest } = mine;
        return void store(rest, `${item.words}: back to its standard key, ${item.std}.`);
      }
      void store({ ...mine, [item.id!]: k }, `${item.words} is now ${k}. ${item.std} works too.`);
    };
    window.addEventListener("keydown", onKey, true);
    return () => {
      capture.on = false;
      window.removeEventListener("keydown", onKey, true);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [waiting, mine]);

  const changed = Object.keys(mine).length;
  return (
    <Page title="Keys" note="Every key of Photo Review, by task. Change… then press the new key; Esc leaves it as it was. The standard key keeps working too.">
      {KEY_GROUPS.map((g) => (
        <section key={g.group} className="st-section" aria-label={g.group}>
          <h3 className="st-h">{g.group}</h3>
          <table className="st-keys">
            <tbody>
              {g.items.map((i) => {
                const now = i.id ? mine[i.id] : undefined;
                return (
                  <tr key={i.keys}>
                    <td className="st-keys-key">
                      <span className="kbd big">{waiting === i ? "Press a key…" : (now ?? i.keys)}</span>
                    </td>
                    <td>
                      {i.words}
                      {now && <span className="muted"> · standard {i.std}</span>}
                    </td>
                    <td className="st-keys-do">
                      {i.id ? (
                        <>
                          <button className="btn" onClick={() => setWaiting(i)}>
                            Change…
                          </button>
                          {now && (
                            <button
                              className="btn"
                              onClick={() => {
                                const { [i.id!]: _gone, ...rest } = mine;
                                void store(rest, `${i.words}: back to ${i.std}.`);
                              }}
                            >
                              Standard
                            </button>
                          )}
                        </>
                      ) : (
                        <button className="btn ghost" onClick={() => notify(`${i.keys} is a set of keys that stays as it is.`)}>
                          Fixed
                        </button>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </section>
      ))}
      <div className="st-row-line">
        <span className="st-note">{changed ? `${changed} key${changed === 1 ? "" : "s"} changed.` : "Every key is standard."}</span>
        <button
          className="btn"
          onClick={() => (changed ? void store({}, "Every key is back to its standard.") : notify("Every key is already standard."))}
        >
          Put every key back
        </button>
      </div>
    </Page>
  );
}
