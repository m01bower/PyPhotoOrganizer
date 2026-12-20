/**
 * The rule builder of the filter window (Spec 7, Filter window), shared by every place a filter is
 * built: the Filter window (Ctrl+F) and a filter album in the album editor. Left: every filter in
 * boxed sections (When, Where, What, Marks, Date quality); clicking a line opens its controls under
 * it (RuleEditor), and a pin at the right end puts it on the bar. Right: Your filter, the rules and
 * groups built so far, with "and"/"or" switchable between rules and Add a group for bracketed sets.
 * useFilterPreview gives the plain-English sentence and the live photo count.
 */
import { useLibraryVersion } from "../state/changes";
import { useEffect, useMemo, useState } from "react";
import { ChevronDown, Pin, Plus, X } from "lucide-react";
import { call } from "../api/client";
import { RULE_WORDS, SECTIONS, combineFilters, makeFilter, ruleWords, sectionsFor } from "../api/filters";
import type { Filter, FilterGroup, FilterItem, FilterRule, RuleKind } from "../api/types";
import { useFeatures } from "../settings/holidaysFeature";
import { useNotices } from "../state/notices";
import { FilterLine } from "./FilterLine";
import "./filter.css";

type Path = number[];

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

/** The n-th rule of a kind in a group set to rule (null removes it); n past the end adds one, joined with and. */
function setNthRuleIn(g: FilterGroup, kind: RuleKind, n: number, rule: FilterRule | null): FilterGroup {
  const at = g.items.map((it, i) => (it.node.type === "rule" && it.node.kind === kind ? i : -1)).filter((i) => i >= 0)[n];
  if (at === undefined) return rule ? { ...g, items: [...g.items, { join: "and", node: rule }] } : g;
  const items = [...g.items];
  if (rule) items[at] = { ...items[at], node: rule };
  else items.splice(at, 1);
  return { ...g, items };
}

export interface FilterPreviewState {
  /** Photos matching the filter combined with the base; null while counting or unreadable. */
  count: number | null;
  sentence: string;
  /** Photos the base alone holds (the whole library without a base). */
  total: number | null;
}

/** The sentence and live count of a filter as it is built, asked 200 ms after the last change. */
export function useFilterPreview(draft: Filter, base: Filter | null): FilterPreviewState {
  const [preview, setPreview] = useState<FilterPreviewState>({ count: null, sentence: "", total: null });
  const draftKey = JSON.stringify(draft);
  useEffect(() => {
    let live = true;
    const t = setTimeout(async () => {
      try {
        const [mine, all, whole] = await Promise.all([
          call("filters/preview_filter", { filter: draft }),
          call("filters/preview_filter", { filter: combineFilters(base, draft) ?? makeFilter() }),
          call("filters/preview_filter", { filter: base ?? makeFilter() }),
        ]);
        if (live) setPreview({ count: all.count, sentence: draft.root.items.length ? mine.description : "Every photo", total: whole.count });
      } catch (e) {
        if (live) setPreview({ count: null, sentence: e instanceof Error && "plain" in e ? String((e as { plain: string }).plain) : "This filter cannot be read yet.", total: null });
      }
    }, 200);
    return () => {
      live = false;
      clearTimeout(t);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [draftKey, base]);
  return preview;
}

export function FilterBuilder({ value, onChange, find = "" }: {
  value: Filter;
  onChange: (f: Filter) => void;
  /** Words typed in "Find a filter": only matching lines are shown. */
  find?: string;
}) {
  const { fail } = useNotices();
  const [target, setTarget] = useState<Path>([]);
  const [openLine, setOpenLine] = useState<RuleKind | null>(null);
  const [folded, setFolded] = useState<string[]>([]);
  const [shortcuts, setShortcuts] = useState<string[]>([]);

  const settingsVersion = useLibraryVersion("settings");
  useEffect(() => {
    call("filters/get_filter_bar_shortcuts", {})
      .then((b) => setShortcuts(b.shortcuts))
      .catch(() => setShortcuts([]));
  }, [settingsVersion]);

  // Cleared: new rules go to the top again.
  const empty = value.root.items.length === 0;
  useEffect(() => {
    if (empty) setTarget([]);
  }, [empty]);

  const targetGroup = groupAt(value.root, target);
  const setRule = (kind: RuleKind, rule: FilterRule | null) => onChange({ ...value, root: updateGroup(value.root, target, (g) => setRuleIn(g, kind, rule)) });
  // Where a line's rule is when the group new rules go to has none: shown lit, but a click starts
  // that filter in the target group, so the same filter can sit in two groups.
  const placeOf = (kind: RuleKind): Path | null => {
    const has = (g: FilterGroup) => g.items.some((i) => i.node.type === "rule" && i.node.kind === kind);
    const walk = (g: FilterGroup, path: Path): Path | null => {
      if (has(g)) return path;
      for (let i = 0; i < g.items.length; i++) {
        const n = g.items[i].node;
        const found = n.type === "group" ? walk(n, [...path, i]) : null;
        if (found) return found;
      }
      return null;
    };
    return has(targetGroup) ? target : walk(value.root, []);
  };
  // Date may hold several rules in one group ("Add another date rule"): the first is the line's own.
  const moreOf = (kind: RuleKind) => {
    const all = targetGroup.items.map((i) => i.node).filter((n): n is FilterRule => n.type === "rule" && n.kind === kind);
    const change = (n: number, r: FilterRule | null) => onChange({ ...value, root: updateGroup(value.root, target, (g) => setNthRuleIn(g, kind, n, r)) });
    return { rules: all.slice(1), onChangeAt: (i: number, r: FilterRule | null) => change(i + 1, r), onAdd: (r: FilterRule) => change(all.length, r) };
  };
  const ruleIn = (path: Path | null, kind: RuleKind) =>
    path ? groupAt(value.root, path).items.map((i) => i.node).find((n): n is FilterRule => n.type === "rule" && n.kind === kind) : undefined;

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
    walk(value.root);
    return count;
  }, [value]);

  const on = useFeatures();
  const words = find.trim().toLowerCase();

  return (
    <div className="filter-body">
      <div className="filter-left">
        {sectionsFor(on).map((sec) => {
          const kinds = sec.kinds.filter((k) => !words || RULE_WORDS[k].toLowerCase().includes(words) || sec.title.toLowerCase().includes(words));
          if (!kinds.length) return null;
          const pinId = `section:${sec.key}`;
          // Finding a filter unfolds every section that holds it.
          const isOpen = !!words || !folded.includes(sec.key);
          const n = setCount.get(sec.key);
          return (
            <section key={sec.key} className={`box fbox${isOpen ? " open" : ""}`}>
              <div className="box-head">
                <button
                  className="box-toggle"
                  aria-expanded={isOpen}
                  onClick={() => setFolded(isOpen ? [...folded, sec.key] : folded.filter((k) => k !== sec.key))}
                >
                  <ChevronDown size={13} aria-hidden="true" className={isOpen ? "" : "folded"} />
                  <span className="box-title">{sec.title}</span>
                </button>
                {n ? <span className="box-set">{n} set</span> : null}
                <button className={`pin${shortcuts.includes(pinId) ? " on" : ""}`} title="Show on bar" aria-label={`Show ${sec.title} on bar`} aria-pressed={shortcuts.includes(pinId)} onClick={() => void togglePin(pinId)}>
                  <Pin size={13} aria-hidden="true" />
                </button>
              </div>
              {isOpen && (
                <div className="box-body lines">
                  {kinds.map((k) => {
                    const rule = ruleIn(target, k);
                    const rid = `rule:${k}`;
                    return (
                      <FilterLine
                        key={k}
                        kind={k}
                        rule={rule}
                        elsewhere={rule ? undefined : ruleIn(placeOf(k), k)}
                        more={k === "date_window" ? moreOf(k) : undefined}
                        onChange={(r) => setRule(k, r)}
                        open={openLine === k}
                        onToggle={() => setOpenLine(openLine === k ? null : k)}
                        pin={{ on: shortcuts.includes(rid), toggle: () => void togglePin(rid) }}
                      />
                    );
                  })}
                </div>
              )}
            </section>
          );
        })}
      </div>
      <div className="filter-right" aria-label="Your filter">
        <div className="your-filter-title">Your filter</div>
        <GroupView group={value.root} path={[]} target={target} setTarget={setTarget} active={openLine ? { kind: openLine, path: placeOf(openLine) ?? target } : null} onChange={(g) => onChange({ ...value, root: g })} top />
        <button
          className="link add-link"
          onClick={() => {
            const root = value.root;
            // The loose top-level rules become Group 1, so groups read as Group 1 and Group 2.
            const loose = root.items.filter((i) => i.node.type === "rule");
            const groups = root.items.filter((i) => i.node.type === "group");
            const items: FilterItem[] = [...groups];
            if (loose.length) items.unshift({ join: "and", node: { type: "group", negate: false, items: loose } });
            items.push({ join: "and", node: { type: "group", negate: false, items: [] } });
            onChange({ ...value, root: { ...root, items } });
            setTarget([items.length - 1]);
          }}
        >
          <Plus size={14} aria-hidden="true" /> Add a group
        </button>
      </div>
    </div>
  );
}

function GroupView({ group, path, target, setTarget, active, onChange, onRemove, number, top = false }: {
  group: FilterGroup;
  path: Path;
  target: Path;
  setTarget: (p: Path) => void;
  /** The line open on the left and the group its rule is in: that rule's card is highlighted. */
  active: { kind: RuleKind; path: Path } | null;
  onChange: (g: FilterGroup) => void;
  onRemove?: () => void;
  number?: number;
  top?: boolean;
}) {
  const isTarget = JSON.stringify(path) === JSON.stringify(target);
  let groupNo = 0;
  const body = (
    <>
      {group.items.length === 0 &&
        (top ? (
          <div className="rules-empty">
            <strong>No rules yet</strong>
            <span>Click a value on a line on the left, such as a year or a camera, or Set for more choices. Until then every photo is shown.</span>
          </div>
        ) : (
          <div className="muted small">Empty: new rules go here when chosen.</div>
        ))}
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
                {it.join} <ChevronDown size={11} aria-hidden="true" />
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
                active={active}
                number={n}
                onChange={(g) => onChange({ ...group, items: group.items.map((x, j) => (j === i ? { ...x, node: g } : x)) })}
                onRemove={() => {
                  remove();
                  setTarget([]);
                }}
              />
            </div>
          );
        }
        const r = it.node;
        const w = ruleWords(r);
        return (
          <div key={i}>
            {join}
            <div className={`rule-card${active && active.kind === r.kind && JSON.stringify(active.path) === JSON.stringify(path) ? " active" : ""}`}>
              <div>
                <span className="muted">{w.name}</span> {w.not ? <span className="not">is not</span> : <span className="muted">is</span>}
                <div>
                  <strong>{w.value}</strong>
                </div>
              </div>
              <button className="chip-x" aria-label={`Remove ${w.name}`} onClick={remove}>
                <X size={16} aria-hidden="true" />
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
        <strong>Group {number ?? ""}</strong>
        <button className="link small group-not" title="Switch between is and is not" onClick={() => onChange({ ...group, negate: !group.negate })}>
          {group.negate ? <span className="not">is not</span> : "is"}
        </button>
        <span className="spacer" />
        {isTarget ? (
          <span className="accent small">New rules go here</span>
        ) : (
          <button className="link small add-here" onClick={() => setTarget(path)}>
            Add here
          </button>
        )}
        {onRemove && (
          <button className="chip-x" aria-label="Remove this group" onClick={onRemove}>
            <X size={16} aria-hidden="true" />
          </button>
        )}
      </div>
      {body}
    </div>
  );
}
