/**
 * One filter line (Spec 7, Filter window; boards FilterFinalWindow and FilterFinalMarks): the
 * filter's name, its common choices right on the line, then "All 8", "Set" or "Close" at the right
 * end, which opens its full controls (RuleEditor) under it. Used by the filter window's sections
 * and the filter bar's drop-downs. A chosen choice is highlighted; under "is not" it shows in red.
 */
import { useEffect, useState } from "react";
import { ChevronDown, Pin } from "lucide-react";
import { call } from "../api/client";
import { COLOURS, DATE_FLAGS, ISSUE_WORDS, LIBRARY_NAMES, RULE_WORDS, ruleValue, statusWords } from "../api/filters";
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

const YES_NO: RuleKind[] = ["favourite", "red_x", "date_conflict", "has_place"];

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
async function groups(level: "camera" | "original_folder" | "city" | "year") {
  const g = await call("filters/list_photo_groups", { filter: null, group_by: [level], page_size: 200 });
  return byCount(g.groups.items.filter((x) => x.level === 1 && x.keys[0] !== "none"));
}

/** The options a line lists, from the engine; empty for lines without a list. */
async function loadOptions(kind: RuleKind): Promise<Option<string | number>[]> {
  switch (kind) {
    case "years":   // the years the library has photos in, newest first
      return (await groups("year"))
        .filter((g) => /^\d{4}$/.test(String(g.keys[0])))
        .sort((a, b) => Number(b.keys[0]) - Number(a.keys[0]))
        .map((g) => ({ value: Number(g.keys[0]), label: String(g.keys[0]) }));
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
    case "library": {
      const sources = (await call("imports/list_import_sources", { page_size: 200 })).items;
      sources.forEach((x) => LIBRARY_NAMES.set(x.root_id, x.name));
      return sources.map((x) => ({ value: x.root_id, label: x.name }));
    }
    default:
      return [];
  }
}

const LISTED: RuleKind[] = ["years", "holidays", "gps_area", "original_folder", "camera", "library", "import_session", "tag", "in_album"];

/** A pick that sets one number range (folder reliability, photos in the folder). */
function rangePick(kind: RuleKind, label: string, min: number | null, max: number | null): Pick {
  const same = (r?: FilterRule) => r?.number_ranges?.length === 1 && (r.number_ranges[0].min ?? null) === min && (r.number_ranges[0].max ?? null) === max;
  return { label, on: same, apply: (r) => (same(r) ? null : rule(kind, { number_ranges: [{ min, max }] }, r)) };
}

/** Status keywords the old app's catalogues used (Spec 3); any other is typed under Set. */
export const STATUS_KEYWORDS = ["Wrong Dates", "To Be Indexed", "Import Files"];

/** The line's common choices and how many options it has in all (null: no list). */
export function useLinePicks(kind: RuleKind): { picks: Pick[]; total: number | null; none: boolean } {
  const [loaded, setLoaded] = useState<Option<string | number>[] | null>(null);
  const listed = LISTED.includes(kind);
  useEffect(() => {
    if (!listed) return;
    let live = true;
    loadOptions(kind)
      .then((o) => live && setLoaded(o))
      .catch(() => live && setLoaded([]));
    return () => {
      live = false;
    };
  }, [kind, listed]);
  const options = loaded ?? [];
  return { ...linePicks(kind, options), none: listed && loaded !== null && loaded.length === 0 };
}

/** What a listed line says when the library has none of its values yet (a fresh library). */
export const NONE_YET: Partial<Record<RuleKind, string>> = {
  years: "No dated photos yet",
  holidays: "No holidays",
  gps_area: "No places yet",
  original_folder: "No folders yet",
  camera: "No cameras yet",
  library: "No sources yet",
  import_session: "No imports yet",
  tag: "No tags yet",
  in_album: "No albums yet",
};

function linePicks(kind: RuleKind, options: Option<string | number>[]): { picks: Pick[]; total: number | null } {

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
    case "has_place":
      return { picks: yesNo(kind), total: null };

    case "years":
      return { picks: options.slice(0, SHOWN - 1).map((o) => listPick(kind, "years", o)), total: options.length };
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
    case "library":
      return { picks: options.slice(0, SHOWN).map((o) => listPick(kind, "root_ids", o)), total: options.length };
    case "date_conflict":
      return { picks: yesNo(kind), total: null };
    case "date_flag":
      return {
        picks: (["midnight", "lone_date", "unset_clock"] as const).map((f) => listPick(kind, "issues", { value: f, label: ISSUE_WORDS[f] })),
        total: DATE_FLAGS.length,
      };
    case "folder_reliability":
      return { picks: [rangePick(kind, "90% or more", 90, null), rangePick(kind, "50% or more", 50, null), rangePick(kind, "Under 50%", 0, 49)], total: null };
    case "folder_photos":
      return { picks: [rangePick(kind, "20 or more", 20, null), rangePick(kind, "5 or more", 5, null), rangePick(kind, "Fewer than 5", 0, 4)], total: null };
    case "accepted_by":
      return {
        picks: (["camera", "filename", "folder"] as const).map((w) => listPick(kind, "words", { value: w, label: w[0].toUpperCase() + w.slice(1) })),
        total: null,
      };
    case "status_keyword":
      return { picks: STATUS_KEYWORDS.map((w) => listPick(kind, "words", { value: w, label: statusWords(w) })), total: null };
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
  /**
   * Further rules of this kind in the same group (filter window, Date only): their editors follow the
   * first, and "Add another date rule" starts one, added once it has a value.
   */
  more?: { rules: FilterRule[]; onChangeAt: (i: number, r: FilterRule | null) => void; onAdd: (r: FilterRule) => void };
  /** The pin at the right end (filter window only): whether it is on the bar, and the click. */
  pin?: { on: boolean; toggle: () => void };
}

export function FilterLine({ kind, rule: r, elsewhere, onChange, open, onToggle, more, pin }: Props) {
  // While a further rule is being started: how many there were then. It ends when the parent's list
  // has grown (the new rule's editor keeps its place and state), not before.
  const [addingAt, setAddingAt] = useState<number | null>(null);
  const extra = more?.rules.length ?? 0;
  const adding = addingAt !== null && extra === addingAt;
  useEffect(() => {
    if (addingAt !== null && extra > addingAt) setAddingAt(null);
  }, [addingAt, extra]);
  const { picks, total, none } = useLinePicks(kind);
  const name = RULE_WORDS[kind];
  const shown = r ?? elsewhere;
  const anyOn = picks.some((p) => p.on(shown));
  const moreWord = total !== null && total > picks.length ? `All ${total}` : "Set";
  return (
    <div className={`line${open ? " open" : ""}`}>
      <div className="line-head">
        <button className={`line-name${shown ? " set" : ""}`} aria-expanded={open} onClick={onToggle}>
          {name}
        </button>
        <span className="line-picks">
          {picks.map((p) => {
            const on = p.on(shown);
            // Yes/No lines say No themselves; for the rest "is not" turns a chosen value red.
            const not = on && !!shown?.negate && !YES_NO.includes(kind);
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
          {none && !shown && <span className="line-none muted">{NONE_YET[kind] ?? "None yet"}</span>}
          {shown && !anyOn && <span className={`line-value${shown.negate ? " not" : ""}`}>{shown.negate ? "is not " : ""}{ruleValue(shown)}</span>}
        </span>
        <button className="line-more" aria-label={`${open ? "Close" : moreWord} ${name}`} onClick={onToggle}>
          {open ? "Close" : moreWord} <ChevronDown size={12} aria-hidden="true" />
        </button>
        {pin && (
          <button className={`pin${pin.on ? " on" : ""}`} title="Show on bar" aria-label={`Show ${name} on bar`} aria-pressed={pin.on} onClick={pin.toggle}>
            <Pin size={13} aria-hidden="true" />
          </button>
        )}
      </div>
      {open && <RuleEditor key="first" kind={kind} rule={r} onChange={onChange} onAddAnother={more && r && !adding ? () => setAddingAt(extra) : undefined} />}
      {open &&
        more &&
        // One list, keyed by place: the editor being added keeps its state when its rule joins the list.
        [...more.rules, ...(adding ? [undefined] : [])].map((x, i) => (
          <RuleEditor
            key={`more-${i}`}
            kind={kind}
            rule={x}
            onChange={(n) => {
              if (x) more.onChangeAt(i, n);
              else if (n) more.onAdd(n);
            }}
          />
        ))}
    </div>
  );
}
