/**
 * The filter bar (Spec 7, Filter bar): one-click shortcuts chosen by the operator (default five:
 * Date, Marks, Favourite, Original folder, Issues). A shortcut sets its filter in a small
 * drop-down; each filter in use shows its value with × to remove it. + opens a checklist of every
 * section and filter, with Back to the default five once anything changed. Shortcuts can be
 * dragged into any order; a blue line shows where one will land. Pinning never changes the photos.
 */
import { useEffect, useState, type DragEvent } from "react";
import { call } from "../api/client";
import { RULE_WORDS, SECTIONS, makeFilter, ruleOf, ruleValue, withRule } from "../api/filters";
import type { Filter, FilterBarShortcuts, FilterGroup, FilterRule, RuleKind, SavedFilterInfo } from "../api/types";
import { useNotices } from "../state/notices";
import { Popover } from "./Popover";
import { RuleEditor } from "./RuleEditor";

interface Props {
  filter: Filter | null;
  onChange: (f: Filter | null) => void;
  onOpenWindow: () => void;
  onSaved: () => void;
  /** The whole filter shown (sidebar node and bar), for Save. */
  effective: Filter | null;
}

function shortcutWords(s: string, saved: SavedFilterInfo[]): string {
  const [type, value] = s.split(":");
  if (type === "rule") return RULE_WORDS[value as RuleKind] ?? value;
  if (type === "section") return SECTIONS.find((x) => x.key === value)?.title ?? value;
  if (type === "filter") return saved.find((f) => String(f.filter_id) === value)?.name ?? "Saved filter";
  return s;
}

function shortcutKinds(s: string): RuleKind[] {
  const [type, value] = s.split(":");
  if (type === "rule") return [value as RuleKind];
  if (type === "section") return SECTIONS.find((x) => x.key === value)?.kinds ?? [];
  return [];
}

export function nodeWords(n: FilterRule | FilterGroup): string {
  if (n.type === "group") return `(${n.items.length} rule${n.items.length === 1 ? "" : "s"})`;
  return ruleValue(n);
}

export function FilterBar({ filter, onChange, onOpenWindow, onSaved, effective }: Props) {
  const { notify, fail } = useNotices();
  const [bar, setBar] = useState<FilterBarShortcuts | null>(null);
  const [saved, setSaved] = useState<SavedFilterInfo[]>([]);
  const [open, setOpen] = useState<string | null>(null);
  const [dragging, setDragging] = useState<number | null>(null);
  const [dropAt, setDropAt] = useState<number | null>(null);
  const [saveName, setSaveName] = useState("");

  useEffect(() => {
    call("filters/get_filter_bar_shortcuts", {})
      .then(setBar)
      .catch(() => setBar({ shortcuts: ["rule:date_window", "section:marks", "rule:favourite", "rule:original_folder", "rule:issue"], is_default: true }));
    call("filters/list_saved_filters", { page_size: 200 })
      .then((p) => setSaved(p.items))
      .catch(() => setSaved([]));
  }, []);

  const saveShortcuts = async (list: string[] | null) => {
    try {
      setBar(await call("filters/set_filter_bar_shortcuts", { shortcuts: list }));
    } catch (e) {
      fail(e, "Changing the filter bar");
    }
  };

  const setRule = (kind: RuleKind, rule: FilterRule | null) => {
    const next = withRule(filter, kind, rule);
    onChange(next.root.items.length ? next : null);
  };

  const items = filter?.root.items ?? [];
  const shortcuts = bar?.shortcuts ?? [];

  const onDrop = (e: DragEvent) => {
    e.preventDefault();
    if (dragging === null || dropAt === null) return;
    const list = [...shortcuts];
    const [moved] = list.splice(dragging, 1);
    list.splice(dropAt > dragging ? dropAt - 1 : dropAt, 0, moved);
    setDragging(null);
    setDropAt(null);
    void saveShortcuts(list);
  };

  const allChoices: string[] = [
    // A section of one rule (Whose photos) is listed once, as the section.
    ...SECTIONS.flatMap((s) => [`section:${s.key}`, ...(s.kinds.length > 1 ? s.kinds.map((k) => `rule:${k}`) : [])]),
    ...saved.map((f) => `filter:${f.filter_id}`),
  ];

  return (
    <div className="filter-bar">
      <button className="filter-btn" onClick={onOpenWindow} title="Filter window (Ctrl+F)">
        <span aria-hidden="true">⏷</span> Filter
      </button>
      <div className="filter-rows">
        <div className="shortcuts" onDragOver={(e) => e.preventDefault()} onDrop={onDrop}>
          {shortcuts.map((s, i) => {
            const kinds = shortcutKinds(s);
            const inUse = kinds.some((k) => ruleOf(filter, k));
            return (
              <div
                key={s}
                className={`shortcut-wrap${dropAt === i && dragging !== null ? " drop-before" : ""}`}
                draggable
                onDragStart={() => setDragging(i)}
                onDragEnd={() => {
                  setDragging(null);
                  setDropAt(null);
                }}
                onDragOver={(e) => {
                  e.preventDefault();
                  const r = (e.currentTarget as HTMLElement).getBoundingClientRect();
                  setDropAt(e.clientX > r.left + r.width / 2 ? i + 1 : i);
                }}
              >
                <button className={`shortcut${inUse ? " in-use" : ""}`} aria-expanded={open === s} onClick={() => setOpen(open === s ? null : s)}>
                  {shortcutWords(s, saved)} <span className="chev">⌄</span>
                </button>
                {open === s && (
                  <Popover onClose={() => setOpen(null)} label={shortcutWords(s, saved)}>
                    {s.startsWith("filter:") ? (
                      <div className="rule-editor">
                        <p>Show the photos of the saved filter “{shortcutWords(s, saved)}”.</p>
                        <button
                          className="btn primary"
                          onClick={async () => {
                            try {
                              const f = await call("filters/get_saved_filter", { filter_id: Number(s.slice(7)) });
                              onChange(f.filter);
                              setOpen(null);
                            } catch (e) {
                              fail(e, "Saved filter");
                            }
                          }}
                        >
                          Use this filter
                        </button>
                      </div>
                    ) : (
                      kinds.map((k) => <RuleEditor key={k} kind={k} rule={ruleOf(filter, k)} onChange={(r) => setRule(k, r)} />)
                    )}
                    <div className="popover-foot">
                      <button className="btn" onClick={() => setOpen(null)}>
                        Done
                      </button>
                    </div>
                  </Popover>
                )}
              </div>
            );
          })}
          <div className={`shortcut-wrap${dropAt === shortcuts.length && dragging !== null ? " drop-before" : ""}`} onDragOver={(e) => { e.preventDefault(); setDropAt(shortcuts.length); }}>
            <button className="shortcut plus" aria-label="Choose what is on the bar" onClick={() => setOpen(open === "+" ? null : "+")}>
              +
            </button>
            {open === "+" && (
              <Popover onClose={() => setOpen(null)} className="checklist" label="Choose what is on the bar">
                <div className="muted small">Shown on the bar. Pinning never changes which photos are shown.</div>
                {allChoices.map((c) => (
                  <label key={c} className={c.startsWith("section:") ? "check section" : "check"}>
                    <input
                      type="checkbox"
                      checked={shortcuts.includes(c)}
                      onChange={() => void saveShortcuts(shortcuts.includes(c) ? shortcuts.filter((x) => x !== c) : [...shortcuts, c])}
                    />
                    {shortcutWords(c, saved)}
                  </label>
                ))}
                {bar && !bar.is_default && (
                  <button className="link" onClick={() => void saveShortcuts(null)}>
                    Back to the default five
                  </button>
                )}
              </Popover>
            )}
          </div>
          <span className="spacer" />
          <button className="btn ghost" onClick={() => (filter ? onChange(null) : notify("No filter to clear: every photo of this view is shown."))}>
            Clear
          </button>
          <div className="shortcut-wrap">
            <button className="btn ghost" aria-expanded={open === "save"} onClick={() => setOpen(open === "save" ? null : "save")}>
              Save ⌄
            </button>
            {open === "save" && (
              <Popover onClose={() => setOpen(null)} className="right" label="Save">
                <div className="rule-editor">
                  <label className="col">
                    Name of the saved filter
                    <input className="input" autoFocus value={saveName} onChange={(e) => setSaveName(e.target.value)} onKeyDown={(e) => e.stopPropagation()} />
                  </label>
                  <button
                    className="btn primary"
                    onClick={async () => {
                      if (!saveName.trim()) {
                        notify("Give the filter a name first.");
                        return;
                      }
                      try {
                        const f = await call("filters/create_saved_filter", { name: saveName.trim(), filter: effective ?? makeFilter() });
                        notify(`Saved as “${f.name}”`, "done");
                        setSaveName("");
                        setOpen(null);
                        setSaved((s) => [...s, f]);
                        onSaved();
                      } catch (e) {
                        fail(e, "Save as filter");
                      }
                    }}
                  >
                    Save as filter
                  </button>
                  <button className="link" onClick={() => notify("Save as album is not built in the screens yet.")}>
                    Save as album…
                  </button>
                </div>
              </Popover>
            )}
          </div>
        </div>
        {items.length > 0 && (
          <div className="chips-row" aria-label="Filters in use">
            {items.map((it, i) => (
              <span key={i} className="chip-wrap">
                {i > 0 && (
                  <button
                    className="join"
                    title="Switch between and and or"
                    onClick={() => {
                      if (!filter) return;
                      const next = filter.root.items.map((x, j) => (j === i ? { ...x, join: x.join === "and" ? ("or" as const) : ("and" as const) } : x));
                      onChange({ ...filter, root: { ...filter.root, items: next } });
                    }}
                  >
                    {it.join}
                  </button>
                )}
                <span className={`chip filter-chip${it.node.type === "rule" && it.node.negate ? " negated" : ""}`}>
                  <button className="chip-open" onClick={() => (it.node.type === "rule" && shortcuts.includes(`rule:${it.node.kind}`) ? setOpen(`rule:${it.node.kind}`) : onOpenWindow())}>
                    <span className="muted">{it.node.type === "rule" ? RULE_WORDS[it.node.kind] : "Group"}</span>
                    {it.node.type === "rule" && it.node.negate && <span className="not"> is not</span>}{" "}
                    <strong>{nodeWords(it.node)}</strong>
                  </button>
                  <button
                    className="chip-x"
                    aria-label="Remove this filter"
                    onClick={() => {
                      if (!filter) return;
                      const rest = filter.root.items.filter((_, j) => j !== i);
                      onChange(rest.length ? { ...filter, root: { ...filter.root, items: rest } } : null);
                    }}
                  >
                    ×
                  </button>
                </span>
              </span>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
