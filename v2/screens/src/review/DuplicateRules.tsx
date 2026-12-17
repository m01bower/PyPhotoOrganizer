/**
 * Duplicate rules (Spec 7): what counts as the same picture, which copy is kept, what happens when
 * details differ, and how close in time similar photos are. Each change is saved at once and the
 * list counts change with it; nothing is settled until the operator presses Settle.
 */
import { useEffect, useState } from "react";
import { ChevronUp } from "lucide-react";
import { call } from "../api/client";
import type { DuplicateRules, DuplicateRulesSaved } from "../api/types";
import { useNotices } from "../state/notices";
import { SAME_PICTURE, TIE_WORDS, rulesCountWords } from "./words";

interface Props {
  onDone: () => void;
  /** The rules were saved: the Duplicates list reloads with the new counts. */
  onSaved: (saved: DuplicateRulesSaved) => void;
}

export function DuplicateRulesPanel({ onDone, onSaved }: Props) {
  const { fail, notify } = useNotices();
  const [rules, setRules] = useState<DuplicateRules | null>(null);
  const [counts, setCounts] = useState<{ nothing: number; need: number } | null>(null);
  const [folders, setFolders] = useState<string[]>([]);

  useEffect(() => {
    let live = true;
    call("merge/get_duplicate_rules", {})
      .then((r) => live && setRules(r))
      .catch((e) => live && fail(e, "Reading the duplicate rules"));
    call("merge/list_duplicate_groups", { page_size: 500 })
      .then((p) => {
        if (!live) return;
        const need = p.items.filter((g) => g.list_kind === "needs_operator").length;
        setCounts({ nothing: p.items.length - need, need });
      })
      .catch(() => undefined);
    call("filters/list_tree_nodes", { tree: "original_folders", page_size: 50 })
      .then((p) => live && setFolders(p.items.map((n) => n.label)))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [fail]);

  const save = async (next: DuplicateRules) => {
    const before = rules;
    setRules(next);
    try {
      const saved = await call("merge/set_duplicate_rules", { rules: next });
      setRules(saved.rules);
      setCounts({ nothing: saved.nothing_to_choose, need: saved.needs_operator });
      onSaved(saved);
    } catch (e) {
      setRules(before);
      fail(e, "Saving the duplicate rules");
    }
  };

  const restore = async () => {
    try {
      const saved = await call("merge/restore_standard_duplicate_rules", {});
      setRules(saved.rules);
      setCounts({ nothing: saved.nothing_to_choose, need: saved.needs_operator });
      onSaved(saved);
      notify("Back to the standard rules", "done");
    } catch (e) {
      fail(e, "Restoring the standard rules");
    }
  };

  if (!rules) {
    return (
      <div className="rv-box" aria-label="Duplicate rules">
        <div className="dr-line">
          <span className="title">Duplicate rules</span>
          <button className="btn primary" onClick={onDone}>
            Done
          </button>
        </div>
        <span className="muted">Loading…</span>
      </div>
    );
  }

  const move = (i: number) => {
    if (i === 0) {
      notify(`${TIE_WORDS[rules.tie_order[0]]} is already first after the largest picture.`, "info");
      return;
    }
    const order = [...rules.tie_order];
    [order[i - 1], order[i]] = [order[i], order[i - 1]];
    void save({ ...rules, tie_order: order });
  };
  const same = SAME_PICTURE.find((s) => s.key === rules.same_picture);

  return (
    <section className="rv-panel-inner" aria-label="Duplicate rules" style={{ display: "flex", flexDirection: "column", gap: 10 }}>
      <div className="dr-head">
        <h2>Duplicate rules</h2>
        <button className="btn primary" onClick={onDone}>
          Done
        </button>
      </div>
      {counts && <span style={{ color: "var(--accent)" }}>{rulesCountWords(counts.nothing, counts.need)}</span>}

      <div className="rv-box dr-box">
        <div className="dp-panel-head">What counts as the same picture</div>
        <div className="seg full" role="group" aria-label="What counts as the same picture">
          {SAME_PICTURE.map((s) => (
            <button key={s.key} className={rules.same_picture === s.key ? "on" : ""} onClick={() => void save({ ...rules, same_picture: s.key })}>
              {s.label}
            </button>
          ))}
        </div>
        <span className="muted">{same?.why} The same file, or exactly the same picture, is always a duplicate.</span>
      </div>

      <div className="rv-box dr-box">
        <div className="dp-panel-head">Which copy to keep</div>
        <div className="dr-order">
          <div>
            <span className="n">1</span> Largest picture <span className="fixed">Always first</span>
          </div>
          {rules.tie_order.map((t, i) => (
            <div key={t}>
              <span className="n">{i + 2}</span> {TIE_WORDS[t]}
              {i > 0 && (
                <button className="btn dr-up" aria-label={`Move up: ${TIE_WORDS[t]}`} title="Move up" onClick={() => move(i)}>
                  <ChevronUp size={12} aria-hidden="true" />
                </button>
              )}
            </div>
          ))}
        </div>
        <span className="muted">Preferred folder</span>
        <div className="seg full" role="group" aria-label="Preferred folder" style={{ flexWrap: "wrap" }}>
          {folders.length ? (
            folders.map((f) => (
              <button key={f} className={rules.preferred_folder === f ? "on" : ""} onClick={() => void save({ ...rules, preferred_folder: rules.preferred_folder === f ? null : f })}>
                {f}
              </button>
            ))
          ) : (
            <button onClick={() => notify("No original folders are known yet; they come with the first import.", "info")}>None yet</button>
          )}
        </div>
      </div>

      <div className="rv-box dr-box">
        <div className="dp-panel-head">When details are different</div>
        <div className="dr-line">
          <span>Stars</span>
          <div className="seg" role="group" aria-label="Stars">
            <button className={rules.stars === "ask" ? "on" : ""} onClick={() => void save({ ...rules, stars: "ask" })}>
              Ask me
            </button>
            <button className={rules.stars === "keep_highest" ? "on" : ""} onClick={() => void save({ ...rules, stars: "keep_highest" })}>
              Keep highest
            </button>
          </div>
        </div>
        <div className="dr-line">
          <span>Captions</span>
          <div className="seg" role="group" aria-label="Captions">
            <button className={rules.captions === "ask" ? "on" : ""} onClick={() => void save({ ...rules, captions: "ask" })}>
              Ask me
            </button>
            <button className={rules.captions === "keep_longest" ? "on" : ""} onClick={() => void save({ ...rules, captions: "keep_longest" })}>
              Keep longest
            </button>
          </div>
        </div>
        <div className="dr-line">
          <span>Dates and places</span>
          <span className="muted">Always ask me</span>
        </div>
      </div>

      <div className="rv-box dr-box">
        <div className="dp-panel-head">Similar photos</div>
        <span className="muted">Shots taken within</span>
        <div className="seg full" role="group" aria-label="Shots taken within">
          {([2, 10, 60] as const).map((s) => (
            <button key={s} className={rules.similar_seconds === s ? "on" : ""} onClick={() => void save({ ...rules, similar_seconds: s })}>
              {s === 60 ? "1 minute" : `${s} seconds`}
            </button>
          ))}
        </div>
        <span className="muted">Similar photos are never settled together.</span>
      </div>

      <span className="muted">Nothing is settled until you press the button. Copies go to Trash, and Undo brings them back.</span>
      <button className="btn" onClick={() => void restore()}>
        Back to the standard rules
      </button>
    </section>
  );
}
