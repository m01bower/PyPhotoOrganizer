/**
 * Building and reading filters on the screen side: the Filter tree of types.ts (rules and groups
 * joined with "and" or "or"), short labels for the filter bar, and plain words for issues.
 * The engine is the judge of a filter (preview_filter gives the count and the sentence); these
 * helpers only make the shapes and the short words on chips.
 */
import { personName } from "../people/people";
import type {
  Feature,
  ColourLabel,
  DateUnknown,
  Filter,
  FilterGroup,
  FilterItem,
  FilterRule,
  GroupLevel,
  IssueKind,
  JoinWord,
  RuleKind,
} from "./types";

export const FILTER_VERSION = 1;

export function emptyGroup(): FilterGroup {
  return { type: "group", negate: false, items: [] };
}

export function makeFilter(rules: FilterRule[] = [], join: JoinWord = "and"): Filter {
  return {
    version: FILTER_VERSION,
    include_in_review: false,
    root: { type: "group", negate: false, items: rules.map((node) => ({ join, node })) },
  };
}

export function isEmptyFilter(f: Filter | null | undefined): boolean {
  return !f || f.root.items.length === 0;
}

/** The sidebar node's filter and the filter bar's rules together ("and"). */
export function combineFilters(...filters: (Filter | null | undefined)[]): Filter | null {
  const used = filters.filter((f): f is Filter => !isEmptyFilter(f));
  // An empty filter with the in-review switch on (All photos, CC-010) still turns it on.
  const inReview = filters.some((f) => !!f?.include_in_review);
  if (used.length === 0) return inReview ? { ...makeFilter(), include_in_review: true } : null;
  if (used.length === 1) return inReview && !used[0].include_in_review ? { ...used[0], include_in_review: true } : used[0];
  const items: FilterItem[] = used.map((f) => ({ join: "and", node: f.root }));
  return {
    version: FILTER_VERSION,
    include_in_review: used.some((f) => f.include_in_review),
    root: { type: "group", negate: false, items },
  };
}

/** The rules at the top level of a filter (what the filter bar shows as chips). */
export function topRules(f: Filter | null | undefined): FilterRule[] {
  if (!f) return [];
  return f.root.items.map((i) => i.node).filter((n): n is FilterRule => n.type === "rule");
}

/** Replace (or add, or with null remove) the top-level rule of one kind. */
export function withRule(f: Filter | null, kind: RuleKind, rule: FilterRule | null): Filter {
  const base = f ?? makeFilter();
  const items = base.root.items.filter((i) => !(i.node.type === "rule" && i.node.kind === kind));
  if (rule) items.push({ join: "and", node: rule });
  return { ...base, root: { ...base.root, items } };
}

export function ruleOf(f: Filter | null | undefined, kind: RuleKind): FilterRule | undefined {
  return topRules(f).find((r) => r.kind === kind);
}

export const ISSUE_WORDS: Record<IssueKind, string> = {
  no_date: "No date of its own",
  partial_date: "Only a month or year",
  dates_disagree: "Dates disagree",
  sidecar_conflict: "Photo and its notes file disagree",
  likely_duplicate: "Looks like a duplicate",
  similar_stack: "Several almost the same",
  before_1900: "Before 1900",
  places_disagree: "Places disagree",
  midnight: "Taken exactly at midnight",
  lone_date: "Date unlike its neighbours",
  batch_stamped_time: "Many photos with one time",
  stale_sidecar: "Notes file older than the photo",
  sidecar_date_from_modified: "Notes file date is a save date",
  unset_clock: "Date/time never set",
  impossible_date: "Impossible date",
  outlier: "Date far from the rest",
  metadata_conflict: "Details disagree",
  underwater_check: "Underwater colours to check",
  iphone_edits: "iPhone edits to check",
  small_picture: "Small picture",
  damaged_file: "Damaged file",
};

/** Worst first: red, then orange, then yellow (Spec 7, Issues box). */
export const ISSUE_SERIOUSNESS: Record<string, "red" | "orange" | "yellow"> = {
  impossible_date: "red",
  dates_disagree: "red",
  sidecar_conflict: "red",
  metadata_conflict: "red",
  damaged_file: "red",
  no_date: "orange",
  places_disagree: "orange",
  likely_duplicate: "orange",
  before_1900: "orange",
  unset_clock: "orange",
  similar_stack: "yellow",
};

export function issueWords(issue: string): string {
  return (ISSUE_WORDS as Record<string, string>)[issue] ?? issue.replace(/_/g, " ");
}

export function issueSeriousness(issue: string): "red" | "orange" | "yellow" {
  return ISSUE_SERIOUSNESS[issue] ?? "yellow";
}

export function sortIssues(issues: string[]): string[] {
  const rank = { red: 0, orange: 1, yellow: 2 };
  return [...issues].sort((a, b) => rank[issueSeriousness(a)] - rank[issueSeriousness(b)]);
}

export const COLOURS: ColourLabel[] = ["Red", "Yellow", "Green", "Blue", "Purple"];

export const RULE_WORDS: Record<RuleKind, string> = {
  date_window: "Date",
  duration: "Time span",
  holidays: "Holiday",
  years: "Year",
  gps_area: "Location",
  original_folder: "Original folder",
  rating: "Rating",
  colour_label: "Colour label",
  favourite: "Favourite",
  red_x: "Red X",
  has_place: "Place",
  date_level: "Date level",
  date_score: "How sure the date is",
  review_status: "Review status",
  issue: "Issues",
  in_album: "Album",
  tag: "Tags",
  camera: "Camera",
  import_session: "One import",
  text: "Words",
  owner: "Whose photos",
  photo_ids: "Chosen photos",
  library: "Library",
  date_conflict: "Date conflict",
  date_flag: "Date flags",
  folder_reliability: "How well the folder's name matches its photos",
  folder_photos: "Photos in folder",
  accepted_by: "Accepted by",
  status_keyword: "Old app's status tags",
  album_folder: "Album folder",
};

/** The issues a Date flags rule names (the engine's DATE_FLAGS, CC-011); the Issues line has the rest. */
export const DATE_FLAGS: IssueKind[] = [
  "midnight", "lone_date", "batch_stamped_time", "stale_sidecar", "sidecar_date_from_modified", "unset_clock", "impossible_date", "outlier",
];

/** The old app's status tags (kept as they are, the rule matches them) in plain words for the screens. */
export const STATUS_KEYWORD_WORDS: Record<string, string> = {
  "Wrong Dates": "Wrong dates",
  "To Be Indexed": "Waiting to be sorted",
  "Import Files": "Waiting to be brought in",
};
export const statusWords = (w: string): string => STATUS_KEYWORD_WORDS[w] ?? w;

/** Library (source) names by root ID, filled as the Library line loads them, for the words on chips. */
export const LIBRARY_NAMES = new Map<number, string>();
/** Album names by ID, filled wherever albums are listed, so an Album chip reads "Italy, and inside it" (D-44). */
export const ALBUM_NAMES = new Map<number, string>();

/** The filter window's sections; each one's pin puts "section:<key>" on the bar. */
export const SECTIONS: { key: string; title: string; kinds: RuleKind[] }[] = [
  { key: "when", title: "When", kinds: ["date_window", "years", "holidays", "duration"] },
  { key: "where", title: "Where", kinds: ["gps_area", "original_folder", "camera", "library", "import_session"] },
  { key: "what", title: "What", kinds: ["tag", "in_album", "text"] },
  { key: "marks", title: "Marks", kinds: ["rating", "colour_label", "favourite", "red_x"] },
  {
    key: "date_quality",
    title: "Date quality",
    kinds: ["date_level", "date_score", "review_status", "issue", "date_conflict", "date_flag", "folder_reliability", "folder_photos", "accepted_by", "status_keyword"],
  },
  { key: "whose", title: "Whose photos", kinds: ["owner"] },
];

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

/** "2019-06-14" -> "14 June 2019"; "2019-06" -> "June 2019"; "2019" stays. */
export function plainDate(iso: string | null | undefined): string {
  if (!iso) return "";
  const m = /^(\d{4})(?:-(\d\d))?(?:-(\d\d))?/.exec(iso);
  if (!m) return iso;
  const [, y, mo, d] = m;
  if (!mo) return y;
  const month = MONTHS[Number(mo) - 1] ?? mo;
  return d ? `${Number(d)} ${month} ${y}` : `${month} ${y}`;
}

function dateRangeWords(start: string | null | undefined, end: string | null | undefined): string {
  if (start && end) {
    if (start === end) return plainDate(start);
    const [sy, sm] = start.split("-");
    const [ey, em] = end.split("-");
    if (sy === ey && sm === em && start.length >= 10 && end.length >= 10) {
      return `${Number(start.slice(8, 10))} to ${plainDate(end)}`;
    }
    return `${plainDate(start)} to ${plainDate(end)}`;
  }
  if (start) return `after ${plainDate(start)}`;
  if (end) return `before ${plainDate(end)}`;
  return "any date";
}

/** "90% or more", "under 50%", "5 to 19 dated photos". */
function numberWords(min: number | null | undefined, max: number | null | undefined, unit: string): string {
  if (max == null) return `${min ?? 0}${unit} or more`;
  if (min == null) return `${max}${unit} or less`;
  return min === max ? `${min}${unit}` : `${min} to ${max}${unit}`;
}

/** The value on a filter bar chip, such as "14 to 21 June 2019" or "4 stars or more". */
export function ruleValue(r: FilterRule): string {
  switch (r.kind) {
    case "date_window":
      return (r.ranges ?? []).map((g) => dateRangeWords(g.start, g.end)).join(" or ");
    case "years":
      return (r.years ?? []).join(", ");
    case "rating": {
      const g = r.number_ranges?.[0];
      if (!g) return "any";
      if (g.max == null) return `${g.min ?? 0} stars or more`;
      if (g.min === g.max) return g.max === 0 ? "no stars" : `${g.max} stars`;
      return `${g.min ?? 0} to ${g.max} stars`;
    }
    case "colour_label":
      return (r.labels ?? []).map((l) => (l === "none" ? "No label" : l)).join(" or ");
    case "favourite":
    case "red_x":
      return r.negate ? "not marked" : "marked";
    case "has_place":
      return r.negate ? "none yet" : "set";
    case "original_folder":
      return r.folder?.split("/").pop() ?? "";
    case "issue":
      return (r.issues ?? []).map(issueWords).join(" or ");
    case "tag":
      return (r.tag_paths ?? []).map((t) => t.split("|").join(" › ")).join(" or ");
    case "in_album": {
      const ids = r.album_ids ?? [];
      if (!ids.length) return "in no album";
      const named = ids.every((id) => ALBUM_NAMES.has(id));
      const words = named ? ids.map((id) => ALBUM_NAMES.get(id)).join(" or ") : `${ids.length} album${ids.length > 1 ? "s" : ""}`;
      return r.include_sub_albums ? `${words}, and inside ${ids.length > 1 ? "them" : "it"}` : words;
    }
    case "album_folder": {
      const id = r.album_ids?.[0];
      const name = (id !== undefined && ALBUM_NAMES.get(id)) || "the album";
      return [name, ...(r.folder ?? "").split("/").filter(Boolean)].join(" › ") + (r.include_below ? ", and inside it" : "");
    }
    case "camera":
      return (r.cameras ?? []).join(" or ");
    case "gps_area":
      return r.area?.place_name ?? "an area";
    case "text":
      return r.text ?? "";
    case "date_level":
      return (r.levels ?? []).join(", ");
    case "review_status":
      return (r.statuses ?? []).join(" or ");
    case "import_session":
      return r.session_ids?.length === 1 ? "1 source" : `${(r.session_ids?.length ?? 0).toLocaleString()} sources`;
    case "owner":
      return (r.person_ids ?? []).map(personName).join(" or ");
    case "photo_ids":
      return `${r.photo_ids?.length ?? 0} chosen photo${r.photo_ids?.length === 1 ? "" : "s"}`;
    case "library":
      return (r.root_ids ?? []).map((id) => LIBRARY_NAMES.get(id) ?? `library ${id}`).join(" or ");
    case "date_conflict":
      return r.negate ? "none found" : "found";
    case "date_flag":
      return (r.issues ?? []).map(issueWords).join(" or ");
    case "folder_reliability":
      return (r.number_ranges ?? []).map((g) => numberWords(g.min, g.max, "%")).join(" or ");
    case "folder_photos":
      return (r.number_ranges ?? []).map((g) => numberWords(g.min, g.max, " dated photos")).join(" or ");
    case "accepted_by":
    case "status_keyword":
      return (r.words ?? []).map(statusWords).join(" or ");
    default:
      return "set";
  }
}

export const GROUP_LEVEL_WORDS: Partial<Record<GroupLevel, string>> = {
  day: "Day",
  month: "Month",
  year: "Year",
  holiday: "Holiday",
  country: "Country",
  region: "Region",
  city: "Location",
  original_folder: "Original folder",
  folder: "Folders, as a tree",
  camera: "Camera",
  import_session: "One import",
  album: "Album",
  tag: "Tag",
  rating: "Rating",
  colour_label: "Colour label",
  date_level: "Date level",
  issue: "Issues",
  duplicate_group: "Duplicate group",
  camera_batch: "Camera batch",
  time_cluster: "Time cluster",
};

/** The Group by menu, in the filter sections' order (Spec 7, Grid). */
/** The sections with only what Settings › Features has on (a filter of a feature that is off is refused by the engine). */
const FEATURE_OF: Partial<Record<RuleKind | GroupLevel, Feature>> = {
  tag: "tags", holidays: "holidays", holiday: "holidays", rating: "ratings_labels", colour_label: "ratings_labels",
};
export function sectionsFor(on: (f: Feature) => boolean): typeof SECTIONS {
  return SECTIONS.map((s) => ({ ...s, kinds: s.kinds.filter((k) => kindOn(on, k)) })).filter((s) => s.kinds.length);
}
export function groupSectionsFor(on: (f: Feature) => boolean): typeof GROUP_SECTIONS {
  return GROUP_SECTIONS.map((s) => ({ ...s, levels: s.levels.filter((l) => kindOn(on, l)) })).filter((s) => s.levels.length);
}
export function kindOn(on: (f: Feature) => boolean, kind: RuleKind | GroupLevel): boolean {
  const f = FEATURE_OF[kind];
  return !f || on(f);
}

export const GROUP_SECTIONS: { title: string; levels: GroupLevel[] }[] = [
  { title: "When", levels: ["day", "month", "year", "holiday"] },
  { title: "Where", levels: ["city", "original_folder", "camera", "import_session"] },
  { title: "What", levels: ["album", "tag"] },
  { title: "Marks", levels: ["rating", "colour_label"] },
  { title: "Date quality", levels: ["date_level", "issue", "duplicate_group", "camera_batch", "time_cluster"] },
];

/**
 * A rule as the filter bar and Your filter show it: its name, whether it is "is not", and its value.
 * Rules that are on or off read in plain words, never "yes" or "no": Favourite marked, Red X not
 * marked, Date conflict found or none found.
 */
export function ruleWords(r: FilterRule): { name: string; not: boolean; value: string } {
  if (r.kind === "favourite" || r.kind === "red_x" || r.kind === "date_conflict" || r.kind === "has_place") return { name: RULE_WORDS[r.kind], not: false, value: ruleValue(r) };
  return { name: RULE_WORDS[r.kind], not: !!r.negate, value: ruleValue(r) };
}

function nodeSentence(n: FilterRule | FilterGroup): string {
  if (n.type === "rule") {
    const w = ruleWords(n);
    return `${w.name} ${w.not ? "is not" : "is"} ${w.value}`;
  }
  const inner = n.items
    .map((it, i) => {
      const text = it.node.type === "group" ? `(${nodeSentence(it.node)})` : nodeSentence(it.node);
      if (i === 0) return text;
      // Between groups a plain "and"; between rules ", and", as the filter window's board reads.
      const plain = it.node.type === "group" || n.items[i - 1].node.type === "group";
      return `${plain ? " " : ", "}${it.join} ${text}`;
    })
    .join("");
  return n.negate ? `not (${inner})` : inner;
}

/** "(Date is 14 to 21 June 2019, and Tags is not Family) and (Rating is 4 stars or more, or Favourite is yes)". */
export function filterSentence(f: Filter | null | undefined): string {
  if (!f || !f.root.items.length) return "Every photo";
  return nodeSentence(f.root);
}

/** The date a camera (or a file) wrote when its date and time were never set, as kept among the dates found. */
interface FoundDate {
  value: string;
  precision: string;
  family: string;
  role: string;
  note: string | null;
}

/** "Date/time never set" explained in one plain line, with the photo's own stand-in date (CC-081):
 * "The camera wrote 1 January 2005, 00:01 — a stand-in, not the real date." null when there is none. */
export function standInLine(found: FoundDate[] | null | undefined): string | null {
  const row = found?.find((r) => r.role === "ignored" && /unknown date|clock at zero/.test(r.note ?? ""));
  if (!row) return null;
  const who: Record<string, string> = { camera: "The camera wrote", video: "The camera wrote", gps: "The GPS wrote", filename: "The file name says" };
  const time = row.precision === "time" && row.value.length >= 16 ? `, ${row.value.slice(11, 16)}` : "";
  return `${who[row.family] ?? "The file says"} ${plainDate(row.value.slice(0, 10))}${time} — a stand-in, not the real date.`;
}

/** "Date unknown" answers (CC-082): the picker's words, a hint, and what the right panel says. */
export const UNKNOWN_CHOICES: { about: DateUnknown; words: string; hint: string }[] = [
  { about: "before_1900", words: "Before 1900", hint: "Saved as 1900, so it sorts with the oldest" },
  { about: "before_1950", words: "Old photo (before 1950)", hint: "Saved as 1900, so all old photos sit together" },
  { about: "no_idea", words: "No idea at all", hint: "No date is saved; it sorts at the end" },
];

export const UNKNOWN_WORDS: Record<DateUnknown, string> = {
  before_1900: "Date unknown — before 1900, decided",
  before_1950: "Date unknown — old photo (before 1950), decided",
  no_idea: "Date unknown — no idea at all, decided",
};
