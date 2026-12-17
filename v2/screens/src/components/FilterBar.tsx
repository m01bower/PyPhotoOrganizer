/**
 * The filter bar (Spec 7, Filter bar): one-click shortcuts chosen by the operator (default five:
 * Date, Marks, Favourite, Original folder, Issues). A shortcut sets its filter in a small
 * drop-down; each filter in use shows its value with × to remove it. + opens a checklist of every
 * section and filter, with Back to the default five once anything changed. Shortcuts can be
 * dragged into any order; a blue line shows where one will land. Pinning never changes the photos.
 */
import { useEffect, useState, type DragEvent, type ReactNode } from "react";
import { ChevronDown, Funnel, Plus, X } from "lucide-react";
import { call } from "../api/client";
import { RULE_WORDS, SECTIONS, makeFilter, ruleOf, ruleValue, ruleWords, withRule } from "../api/filters";
import type { Filter, FilterBarShortcuts, FilterGroup, FilterRule, RuleKind, SavedFilterInfo } from "../api/types";
import { useNotices } from "../state/notices";
import { Popover } from "./Popover";
import { FilterLine } from "./FilterLine";
import "./filter.css";

interface Props {
  filter: Filter | null;
  onChange: (f: Filter | null) => void;
  onOpenWindow: () => void;
  onSaved: () => void;
  /** The whole filter shown (sidebar node and bar), for Save. */
  effective: Filter | null;
  /** Save as album…: the filter becomes a filter album (the album screens' dialog). */
  onSaveAsAlbum?: () => void;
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

export function FilterBar({ filter, onChange, onOpenWindow, onSaved, effective, onSaveAsAlbum }: Props) {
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

  const changed = !!bar && !bar.is_default;

  return (
    <div className="filter-bar">
      <button className="filter-btn" onClick={onOpenWindow} title="Filter window (Ctrl+F)">
        <Funnel size={14} aria-hidden="true" /> Filter
      </button>
      <div className="filter-rows">
        <div className="shortcuts" onDragOver={(e) => e.preventDefault()} onDrop={onDrop}>
          {shortcuts.map((s, i) => {
            const kinds = shortcutKinds(s);
            const inUse = kinds.some((k) => ruleOf(filter, k));
            const title = shortcutWords(s, saved);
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
                  {title} <ChevronDown size={12} aria-hidden="true" className="chev" />
                </button>
                {open === s && (
                  <Popover onClose={() => setOpen(null)} className="shortcut-pop" label={title}>
                    <PopHead title={title} onDone={() => setOpen(null)} />
                    {s.startsWith("filter:") ? (
                      <div className="rule-editor">
                        <p>Show the photos of the saved filter “{title}”.</p>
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
                      <ShortcutLines kinds={kinds} filter={filter} setRule={setRule} />
                    )}
                  </Popover>
                )}
              </div>
            );
          })}
          <div className={`shortcut-wrap${dropAt === shortcuts.length && dragging !== null ? " drop-before" : ""}`} onDragOver={(e) => { e.preventDefault(); setDropAt(shortcuts.length); }}>
            <button className="shortcut plus" aria-label="Choose what is on the bar" aria-expanded={open === "+"} onClick={() => setOpen(open === "+" ? null : "+")}>
              <Plus size={15} aria-hidden="true" />
            </button>
            {open === "+" && (
              <Popover onClose={() => setOpen(null)} className="checklist" label="Choose what is on the bar">
                <PopHead title="Show on the bar" onDone={() => setOpen(null)} />
                <div className="check-cols">
                  {SECTIONS.map((sec) => {
                    const id = `section:${sec.key}`;
                    // A section of one rule (Whose photos) is listed once, as the section.
                    const rules = sec.kinds.length > 1 ? sec.kinds : [];
                    return (
                      <CheckBox key={sec.key} head={<Check id={id} words={sec.title} section shortcuts={shortcuts} save={saveShortcuts} />}>
                        {rules.map((k) => (
                          <Check key={k} id={`rule:${k}`} words={RULE_WORDS[k]} shortcuts={shortcuts} save={saveShortcuts} />
                        ))}
                      </CheckBox>
                    );
                  })}
                  {saved.length > 0 && (
                    <CheckBox group={false} head={<span className="check-head-title">Saved filters</span>}>
                      {saved.map((f) => (
                        <Check key={f.filter_id} id={`filter:${f.filter_id}`} words={f.name} shortcuts={shortcuts} save={saveShortcuts} />
                      ))}
                    </CheckBox>
                  )}
                </div>
                <div className="check-foot">
                  <span className="muted">Drag the shortcuts on the bar to change their order. Pinning never changes which photos are shown.</span>
                  {changed && (
                    <button className="link" onClick={() => void saveShortcuts(null)}>
                      Back to the default five
                    </button>
                  )}
                </div>
              </Popover>
            )}
          </div>
          <span className="spacer" />
          <button className="btn ghost" onClick={() => (filter ? onChange(null) : notify("No filter to clear: every photo of this view is shown."))}>
            Clear
          </button>
          <div className="shortcut-wrap">
            <button className="btn ghost" aria-expanded={open === "save"} onClick={() => setOpen(open === "save" ? null : "save")}>
              Save <ChevronDown size={12} aria-hidden="true" />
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
                  <button
                    className="link"
                    onClick={() => {
                      setOpen(null);
                      if (onSaveAsAlbum) onSaveAsAlbum();
                      else notify("Save as album opens from Photo Review's filter bar.");
                    }}
                  >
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
                    className="join plain"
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
                    {it.node.type === "rule" ? (
                      <>
                        <span className="muted">{ruleWords(it.node).name}</span>
                        {ruleWords(it.node).not && <span className="not"> is not</span>} <strong>{ruleWords(it.node).value}</strong>
                      </>
                    ) : (
                      <>
                        <span className="muted">Group</span> <strong>{nodeWords(it.node)}</strong>
                      </>
                    )}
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
                    <X size={12} aria-hidden="true" />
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

/** A drop-down's heading: its title, and Done at the right (boards FilterFinalMarks, FilterFinalAdd). */
function PopHead({ title, onDone }: { title: string; onDone: () => void }) {
  return (
    <div className="pop-head">
      <strong>{title}</strong>
      <button className="btn primary" onClick={onDone}>
        Done
      </button>
    </div>
  );
}

/**
 * A shortcut's drop-down: one filter line per rule, with its common choices; a section (Marks)
 * lists its lines folded, a single filter starts open.
 */
function ShortcutLines({ kinds, filter, setRule }: { kinds: RuleKind[]; filter: Filter | null; setRule: (k: RuleKind, r: FilterRule | null) => void }) {
  const [openLine, setOpenLine] = useState<RuleKind | null>(kinds.length === 1 ? kinds[0] : null);
  return (
    <div className="lines pop-lines">
      {kinds.map((k) => (
        <FilterLine key={k} kind={k} rule={ruleOf(filter, k)} onChange={(r) => setRule(k, r)} open={openLine === k} onToggle={() => setOpenLine(openLine === k ? null : k)} />
      ))}
    </div>
  );
}

/** A section's box in the checklist; ticking its heading puts the whole section on the bar as one shortcut. */
function CheckBox({ head, group = true, children }: { head: ReactNode; group?: boolean; children?: ReactNode }) {
  return (
    <div className="check-box">
      <div className="check-box-head">
        {head}
        {group && <span className="muted small" title="Ticked, the whole section is one shortcut">Group</span>}
      </div>
      {children}
    </div>
  );
}

function Check({ id, words, section = false, shortcuts, save }: { id: string; words: string; section?: boolean; shortcuts: string[]; save: (l: string[]) => Promise<void> }) {
  const on = shortcuts.includes(id);
  return (
    <label className={section ? "check section" : "check"}>
      <input type="checkbox" checked={on} onChange={() => void save(on ? shortcuts.filter((x) => x !== id) : [...shortcuts, id])} />
      {words}
    </label>
  );
}
