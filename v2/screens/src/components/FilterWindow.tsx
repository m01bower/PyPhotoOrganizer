/**
 * The filter window (Spec 7, Filter window), Ctrl+F. Left: every filter in boxed sections
 * (When, Where, What, Marks, Date quality); clicking a line opens its controls under it, and a pin
 * at the right end puts it on the bar. Right: Your filter, the rules and groups built so far, with
 * "and"/"or" switchable between rules and Add a group for bracketed sets; the plain-English sentence
 * and the photo count update as choices change. Show photos applies it; Save saves it.
 */
import { useEffect, useMemo, useState } from "react";
import { call } from "../api/client";
import { RULE_WORDS, SECTIONS, combineFilters, makeFilter, ruleValue, sectionPin } from "../api/filters";
import type { Filter, FilterGroup, FilterItem, FilterRule, RuleKind } from "../api/types";
import { useNotices } from "../state/notices";
import { RuleEditor } from "./RuleEditor";

type Path = number[];

interface Props {
  initial: Filter | null;
  /** The sidebar node's filter, combined with this one for the count. */
  base: Filter | null;
  onShow: (f: Filter | null) => void;
  onClose: () => void;
}

function groupAt(root: FilterGroup, path: Path): FilterGroup {
  let g = root;
  for (const i of path) {
    const n = g.items[i]?.node;
    if (!n || n.type !== "group") return g;
    g = n;
  }
  return g;
}

function updateGroup(root: FilterGroup, path: Path, fn: (g: FilterGroup) => FilterGroup): FilterGroup {
  if (!path.length) return fn(root);
  const [i, ...rest] = path;
  const items = root.items.map((it, j) => (j === i && it.node.type === "group" ? { ...it, node: updateGroup(it.node, rest, fn) } : it));
  return { ...root, items };
}

function setRuleIn(g: FilterGroup, kind: RuleKind, rule: FilterRule | null): FilterGroup {
  const at = g.items.findIndex((i) => i.node.type === "rule" && i.node.kind === kind);
  const items = [...g.items];
  if (rule === null) {
    if (at >= 0) items.splice(at, 1);
  } else if (at >= 0) {
    items[at] = { ...items[at], node: rule };
  } else {
    items.push({ join: "and", node: rule });
  }
  return { ...g, items };
}

export function FilterWindow({ initial, base, onShow, onClose }: Props) {
  const { notify, fail } = useNotices();
  const [draft, setDraft] = useState<Filter>(initial ?? makeFilter());
  const [target, setTarget] = useState<Path>([]);
  const [openLine, setOpenLine] = useState<RuleKind | null>(null);
  const [find, setFind] = useState("");
  const [shortcuts, setShortcuts] = useState<string[]>([]);
  const [preview, setPreview] = useState<{ count: number | null; sentence: string; total: number | null }>({ count: null, sentence: "", total: null });
  const [saveName, setSaveName] = useState<string | null>(null);

  useEffect(() => {
    call("filters/get_filter_bar_shortcuts", {})
      .then((b) => setShortcuts(b.shortcuts))
      .catch(() => setShortcuts([]));
  }, []);

  const draftKey = JSON.stringify(draft);
  useEffect(() => {
    const t = setTimeout(async () => {
      try {
        const [mine, all, whole] = await Promise.all([
          call("filters/preview_filter", { filter: draft }),
          call("filters/preview_filter", { filter: combineFilters(base, draft) ?? makeFilter() }),
          call("filters/preview_filter", { filter: base ?? makeFilter() }),
        ]);
        setPreview({ count: all.count, sentence: draft.root.items.length ? mine.description : "Every photo", total: whole.count });
      } catch (e) {
        setPreview({ count: null, sentence: e instanceof Error && "plain" in e ? String((e as { plain: string }).plain) : "This filter cannot be read yet.", total: null });
      }
    }, 200);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [draftKey, base]);

  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !document.querySelector(".popover")) {
        e.stopPropagation();
        onClose();
      }
    };
    window.addEventListener("keydown", key, true);
    return () => window.removeEventListener("keydown", key, true);
  }, [onClose]);

  const targetGroup = groupAt(draft.root, target);
  const setRule = (kind: RuleKind, rule: FilterRule | null) =>
    setDraft((d) => ({ ...d, root: updateGroup(d.root, target, (g) => setRuleIn(g, kind, rule)) }));

  const togglePin = async (id: string) => {
    const next = shortcuts.includes(id) ? shortcuts.filter((s) => s !== id) : [...shortcuts, id];
    try {
      const b = await call("filters/set_filter_bar_shortcuts", { shortcuts: next });
      setShortcuts(b.shortcuts);
    } catch (e) {
      fail(e, "Show on bar");
    }
  };

  const setCount = useMemo(() => {
    const count = new Map<string, number>();
    const walk = (g: FilterGroup) =>
      g.items.forEach((i) => {
        if (i.node.type === "group") walk(i.node);
        else {
          const sec = SECTIONS.find((s) => s.kinds.includes((i.node as FilterRule).kind));
          if (sec) count.set(sec.key, (count.get(sec.key) ?? 0) + 1);
        }
      });
    walk(draft.root);
    return count;
  }, [draft]);

  const words = find.trim().toLowerCase();

  return (
    <div className="modal-back" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="modal filter-window" role="dialog" aria-label="Filter" aria-modal="true">
        <div className="modal-head">
          <strong>Filter</strong>
          <input className="input find" placeholder="Find a filter" aria-label="Find a filter" value={find} onChange={(e) => setFind(e.target.value)} onKeyDown={(e) => e.stopPropagation()} />
          <span className="muted">📌 Pinned filters stay on the bar</span>
          <span className="spacer" />
          <button className="btn ghost" aria-label="Close" onClick={onClose}>
            ×
          </button>
        </div>
        <div className="filter-body">
          <div className="filter-left">
            {SECTIONS.map((sec) => {
              const kinds = sec.kinds.filter((k) => !words || RULE_WORDS[k].toLowerCase().includes(words) || sec.title.toLowerCase().includes(words));
              if (!kinds.length) return null;
              const pinId = sectionPin(sec);
              return (
                <section key={sec.key} className="box open">
                  <div className="box-head">
                    <span className="box-title">{sec.title}</span>
                    <span className="box-summary">{setCount.get(sec.key) ? `${setCount.get(sec.key)} set` : ""}</span>
                    <button className={`pin${shortcuts.includes(pinId) ? " on" : ""}`} title="Show on bar" aria-label={`Show ${sec.title} on bar`} aria-pressed={shortcuts.includes(pinId)} onClick={() => void togglePin(pinId)}>
                      📌
                    </button>
                  </div>
                  <div className="box-body lines">
                    {kinds.map((k) => {
                      const rule = targetGroup.items.map((i) => i.node).find((n): n is FilterRule => n.type === "rule" && n.kind === k);
                      const rid = `rule:${k}`;
                      return (
                        <div key={k} className="line">
                          <div className="line-head">
                            <button className={`line-name${rule ? " set" : ""}`} aria-expanded={openLine === k} onClick={() => setOpenLine(openLine === k ? null : k)}>
                              {RULE_WORDS[k]}
                            </button>
                            <span className="line-value">{rule ? <span className={rule.negate ? "not" : ""}>{rule.negate ? "is not " : ""}{ruleValue(rule)}</span> : null}</span>
                            <button className="link" onClick={() => setOpenLine(openLine === k ? null : k)}>
                              {openLine === k ? "Close ⌃" : rule ? "Change ⌄" : "Set ⌄"}
                            </button>
                            <button className={`pin${shortcuts.includes(rid) ? " on" : ""}`} title="Show on bar" aria-label={`Show ${RULE_WORDS[k]} on bar`} aria-pressed={shortcuts.includes(rid)} onClick={() => void togglePin(rid)}>
                              📌
                            </button>
                          </div>
                          {openLine === k && <RuleEditor kind={k} rule={rule} onChange={(r) => setRule(k, r)} />}
                        </div>
                      );
                    })}
                  </div>
                </section>
              );
            })}
          </div>
          <div className="filter-right" aria-label="Your filter">
            <div className="your-filter-title">Your filter</div>
            <GroupView
              group={draft.root}
              path={[]}
              target={target}
              setTarget={setTarget}
              onChange={(g) => setDraft({ ...draft, root: g })}
              top
            />
            <button
              className="link"
              onClick={() => {
                const root = draft.root;
                // The loose top-level rules become Group 1, so groups read as Group 1 and Group 2.
                const loose = root.items.filter((i) => i.node.type === "rule");
                const groups = root.items.filter((i) => i.node.type === "group");
                const items: FilterItem[] = [...groups];
                if (loose.length) items.unshift({ join: "and", node: { type: "group", negate: false, items: loose } });
                items.push({ join: "and", node: { type: "group", negate: false, items: [] } });
                setDraft({ ...draft, root: { ...root, items } });
                setTarget([items.length - 1]);
              }}
            >
              + Add a group
            </button>
          </div>
        </div>
        <div className="reads-as">
          <span className="muted">Reads as</span> <span>{preview.sentence}</span>
        </div>
        <div className="modal-foot">
          <strong>
            {preview.count === null ? "…" : preview.count.toLocaleString()}
            {preview.total !== null ? ` of ${preview.total.toLocaleString()}` : ""} photos
          </strong>
          <button className="link" onClick={() => { setDraft(makeFilter()); setTarget([]); }}>
            Clear all
          </button>
          <span className="spacer" />
          {saveName === null ? (
            <button className="btn ghost" onClick={() => setSaveName("")}>
              Save as filter
            </button>
          ) : (
            <span className="row-gap">
              <input className="input" autoFocus placeholder="Name" aria-label="Name of the saved filter" value={saveName} onChange={(e) => setSaveName(e.target.value)} onKeyDown={(e) => e.stopPropagation()} />
              <button
                className="btn"
                onClick={async () => {
                  if (!saveName.trim()) return notify("Give the filter a name first.");
                  try {
                    const f = await call("filters/create_saved_filter", { name: saveName.trim(), filter: combineFilters(base, draft) ?? makeFilter() });
                    notify(`Saved as “${f.name}”`, "done");
                    setSaveName(null);
                  } catch (e) {
                    fail(e, "Save as filter");
                  }
                }}
              >
                Save
              </button>
            </span>
          )}
          <button className="btn" onClick={onClose}>
            Cancel
          </button>
          <button className="btn primary" onClick={() => onShow(draft.root.items.length ? draft : null)}>
            Show photos
          </button>
        </div>
      </div>
    </div>
  );
}

function GroupView({ group, path, target, setTarget, onChange, onRemove, top = false }: {
  group: FilterGroup;
  path: Path;
  target: Path;
  setTarget: (p: Path) => void;
  onChange: (g: FilterGroup) => void;
  onRemove?: () => void;
  top?: boolean;
}) {
  const isTarget = JSON.stringify(path) === JSON.stringify(target);
  let groupNo = 0;
  const body = (
    <>
      {group.items.length === 0 && <div className="muted small">{top ? "No rules yet: choose one on the left." : "Empty: new rules go here when chosen."}</div>}
      {group.items.map((it, i) => {
        const remove = () => onChange({ ...group, items: group.items.filter((_, j) => j !== i) });
        const join =
          i > 0 ? (
            <div className="join-row">
              <button
                className="join"
                title="Switch between and and or"
                onClick={() => onChange({ ...group, items: group.items.map((x, j) => (j === i ? { ...x, join: x.join === "and" ? "or" : "and" } : x)) })}
              >
                {it.join} ⌄
              </button>
            </div>
          ) : null;
        if (it.node.type === "group") {
          groupNo++;
          const n = groupNo;
          return (
            <div key={i}>
              {join}
              <GroupView
                group={it.node}
                path={[...path, i]}
                target={target}
                setTarget={setTarget}
                onChange={(g) => onChange({ ...group, items: group.items.map((x, j) => (j === i ? { ...x, node: g } : x)) })}
                onRemove={() => {
                  remove();
                  setTarget([]);
                }}
                key={n}
              />
            </div>
          );
        }
        const r = it.node;
        return (
          <div key={i}>
            {join}
            <div className="rule-card">
              <div>
                <span className="muted">{RULE_WORDS[r.kind]}</span> {r.negate ? <span className="not">is not</span> : <span className="muted">is</span>}
                <div>
                  <strong>{ruleValue(r)}</strong>
                </div>
              </div>
              <button className="chip-x" aria-label={`Remove ${RULE_WORDS[r.kind]}`} onClick={remove}>
                ×
              </button>
            </div>
          </div>
        );
      })}
    </>
  );
  if (top) return <div className="group-top">{body}</div>;
  return (
    <div className={`group-box${isTarget ? " target" : ""}`}>
      <div className="group-box-head">
        <strong>Group</strong>
        {isTarget ? (
          <span className="accent small">New rules go here</span>
        ) : (
          <button className="link small" onClick={() => setTarget(path)}>
            Add here
          </button>
        )}
        <button className="link small" title="Switch between is and is not" onClick={() => onChange({ ...group, negate: !group.negate })}>
          {group.negate ? <span className="not">is not</span> : "is"}
        </button>
        {onRemove && (
          <button className="chip-x" aria-label="Remove this group" onClick={onRemove}>
            ×
          </button>
        )}
      </div>
      {body}
    </div>
  );
}
