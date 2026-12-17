/**
 * One filter line (Spec 7, Filter window; boards FilterFinalWindow and FilterFinalMarks): the
 * filter's name, its common choices right on the line, then "All 8", "Set" or "Close" at the right
 * end, which opens its full controls (RuleEditor) under it. Used by the filter window's sections
 * and the filter bar's drop-downs. A chosen choice is highlighted; under "is not" it shows in red.
 */
import { useEffect, useState } from "react";
import { ChevronDown, Pin } from "lucide-react";
import { call } from "../api/client";
import { COLOURS, RULE_WORDS, ruleValue } from "../api/filters";
import type { DateRange, FilterRule, RuleKind } from "../api/types";
import { RuleEditor } from "./RuleEditor";

/** A common choice on a line: whether the rule holds it, and the rule after clicking it. */
interface Pick {
  label: string;
  on: (r: FilterRule | undefined) => boolean;
  apply: (r: FilterRule | undefined) => FilterRule | null;
}

interface Option<T> {
  value: T;
  label: string;
}

const SHOWN = 4;

function rule(kind: RuleKind, patch: Partial<FilterRule>, from?: FilterRule): FilterRule {
  return { ...(from ?? { type: "rule", kind }), ...patch, type: "rule", kind };
}

/** A pick that adds or takes away one value of a list; an empty list removes the rule. */
function listPick<T>(kind: RuleKind, field: keyof FilterRule, o: Option<T>, extra: Partial<FilterRule> = {}): Pick {
  const list = (r?: FilterRule) => ((r?.[field] as T[] | undefined) ?? []);
  return {
    label: o.label,
    on: (r) => list(r).includes(o.value),
    apply: (r) => {
      const l = list(r);
      const next = l.includes(o.value) ? l.filter((x) => x !== o.value) : [...l, o.value];
      return next.length ? rule(kind, { [field]: next, ...extra } as Partial<FilterRule>, r) : null;
    },
  };
}

function datePick(label: string, range: DateRange): Pick {
  const same = (r?: FilterRule) => r?.ranges?.length === 1 && r.ranges[0].start === range.start && r.ranges[0].end === range.end;
  return { label, on: same, apply: (r) => (same(r) ? null : rule("date_window", { ranges: [range] }, r)) };
}

function ratingPick(label: string, min: number, max: number | null): Pick {
  const same = (r?: FilterRule) => r?.number_ranges?.length === 1 && r.number_ranges[0].min === min && (r.number_ranges[0].max ?? null) === max;
  return { label, on: same, apply: (r) => (same(r) ? null : rule("rating", { number_ranges: [{ min, max }] }, r)) };
}

function yesNo(kind: RuleKind): Pick[] {
  return [false, true].map((no) => ({
    label: no ? "No" : "Yes",
    on: (r) => !!r && !!r.negate === no,
    apply: (r) => (r && !!r.negate === no ? null : rule(kind, { negate: no })),
  }));
}

function byCount<T extends { count: number }>(items: T[]): T[] {
  return [...items].sort((a, b) => b.count - a.count);
}

/** Groups of the whole library at one level (cameras, folders, cities), most photos first. */
async function groups(level: "camera" | "original_folder" | "city") {
  const g = await call("filters/list_photo_groups", { filter: null, group_by: [level], page_size: 200 });
  return byCount(g.groups.items.filter((x) => x.level === 1 && x.keys[0] !== "none"));
}

/** The options a line lists, from the engine; empty for lines without a list. */
async function loadOptions(kind: RuleKind): Promise<Option<string | number>[]> {
  switch (kind) {
    case "holidays":
      return (await call("filters/list_holidays", { page_size: 100 })).items.map((h) => ({ value: h.holiday_id, label: h.name }));
    case "gps_area":
      return (await groups("city")).map((g) => ({ value: g.label, label: g.label }));
    case "original_folder":
      return (await groups("original_folder")).map((g) => ({ value: g.keys[0], label: g.label.split("/").filter(Boolean).pop() ?? g.label }));
    case "camera":
      return (await groups("camera")).map((g) => ({ value: g.keys[0], label: g.label }));
    case "import_session":
      return (await call("filters/list_tree_nodes", { tree: "import_sessions", page_size: 100 })).items.map((n) => ({ value: n.node_ref.slice("session:".length), label: n.label }));
    case "tag":
      return byCount((await call("ratings/list_tags", { page_size: 200 })).items).map((t) => ({ value: t.tag_path, label: t.name }));
    case "in_album":
      return (await call("albums/list_albums", { include_filter_albums: true, page_size: 200 })).items.map((a) => ({ value: a.album_id, label: a.name }));
    default:
      return [];
  }
}

const LISTED: RuleKind[] = ["holidays", "gps_area", "original_folder", "camera", "import_session", "tag", "in_album"];

/** The line's common choices and how many options it has in all (null: no list). */
export function useLinePicks(kind: RuleKind): { picks: Pick[]; total: number | null } {
  const [options, setOptions] = useState<Option<string | number>[]>([]);
  const listed = LISTED.includes(kind);
  useEffect(() => {
    if (!listed) return;
    let live = true;
    loadOptions(kind)
      .then((o) => live && setOptions(o))
      .catch(() => live && setOptions([]));
    return () => {
      live = false;
    };
  }, [kind, listed]);

  const now = new Date().getFullYear();
  switch (kind) {
    case "date_window":
      return {
        picks: [
          datePick("This year", { start: `${now}-01-01`, end: `${now}-12-31` }),
          datePick("Last year", { start: `${now - 1}-01-01`, end: `${now - 1}-12-31` }),
          datePick("Before 1990", { start: null, end: "1989-12-31" }),
        ],
        total: null,
      };
    case "rating":
      return { picks: [ratingPick("5 stars", 5, 5), ratingPick("4 or more", 4, null), ratingPick("3 or more", 3, null)], total: null };
    case "colour_label":
      return {
        picks: [...COLOURS, "none" as const].map((c) => listPick("colour_label", "labels", { value: c, label: c === "none" ? "No label" : c })),
        total: null,
      };
    case "favourite":
    case "red_x":
      return { picks: yesNo(kind), total: null };
    case "holidays":
      return { picks: options.slice(0, SHOWN - 1).map((o) => listPick(kind, "holiday_ids", o)), total: options.length };
    case "gps_area":
      return {
        picks: options.slice(0, SHOWN).map((o) => ({
          label: o.label,
          on: (r) => r?.area?.shape === "place" && r.area.place_name === o.value,
          apply: (r) => (r?.area?.place_name === o.value ? null : rule(kind, { area: { shape: "place", place_level: "city", place_name: String(o.value) } }, r)),
        })),
        total: options.length,
      };
    case "original_folder":
      return {
        picks: options.slice(0, SHOWN - 1).map((o) => ({
          label: o.label,
          on: (r) => r?.folder === o.value,
          apply: (r) => (r?.folder === o.value ? null : rule(kind, { folder: String(o.value), words: undefined }, r)),
        })),
        total: options.length,
      };
    case "camera":
      return { picks: options.slice(0, SHOWN - 1).map((o) => listPick(kind, "cameras", o)), total: options.length };
    case "import_session":
      return { picks: options.slice(0, SHOWN - 1).map((o) => listPick(kind, "session_ids", o)), total: options.length };
    case "tag":
      return { picks: options.slice(0, SHOWN).map((o) => listPick(kind, "tag_paths", o, { include_below: true })), total: options.length };
    case "in_album":
      return { picks: options.slice(0, SHOWN).map((o) => listPick(kind, "album_ids", o, { include_sub_albums: true })), total: options.length };
    default:
      return { picks: [], total: null };
  }
}

interface Props {
  kind: RuleKind;
  rule: FilterRule | undefined;
  onChange: (rule: FilterRule | null) => void;
  open: boolean;
  onToggle: () => void;
  /** The same filter set in another group of the filter (filter window): shown lit, outlined. */
  elsewhere?: FilterRule;
  /** The pin at the right end (filter window only): whether it is on the bar, and the click. */
  pin?: { on: boolean; toggle: () => void };
}

export function FilterLine({ kind, rule: r, elsewhere, onChange, open, onToggle, pin }: Props) {
  const { picks, total } = useLinePicks(kind);
  const name = RULE_WORDS[kind];
  const shown = r ?? elsewhere;
  const anyOn = picks.some((p) => p.on(shown));
  const more = total !== null && total > picks.length ? `All ${total}` : "Set";
  return (
    <div className={`line${open ? " open" : ""}`}>
      <div className="line-head">
        <button className={`line-name${shown ? " set" : ""}`} aria-expanded={open} onClick={onToggle}>
          {name}
        </button>
        <span className="line-picks">
          {picks.map((p) => {
            const on = p.on(shown);
            // Favourite and Red X say No themselves; for the rest "is not" turns a chosen value red.
            const not = on && !!shown?.negate && kind !== "favourite" && kind !== "red_x";
            return (
              <button
                key={p.label}
                className={`line-pick${on ? " on" : ""}${not ? " not" : ""}${on && !r ? " elsewhere" : ""}`}
                title={on && !r ? "Set in another group; a click adds it to the group new rules go to" : undefined}
                aria-pressed={on}
                aria-label={`${name}: ${p.label}`}
                onClick={() => onChange(p.apply(r))}
              >
                {p.label}
              </button>
            );
          })}
          {shown && !anyOn && <span className={`line-value${shown.negate ? " not" : ""}`}>{shown.negate ? "is not " : ""}{ruleValue(shown)}</span>}
        </span>
        <button className="line-more" aria-label={`${open ? "Close" : more} ${name}`} onClick={onToggle}>
          {open ? "Close" : more} <ChevronDown size={12} aria-hidden="true" />
        </button>
        {pin && (
          <button className={`pin${pin.on ? " on" : ""}`} title="Show on bar" aria-label={`Show ${name} on bar`} aria-pressed={pin.on} onClick={pin.toggle}>
            <Pin size={13} aria-hidden="true" />
          </button>
        )}
      </div>
      {open && <RuleEditor kind={kind} rule={r} onChange={onChange} />}
    </div>
  );
}
