/**
 * Plain words for Needs review, Duplicates and the duplicate rules (Spec 7), kept apart from the
 * components so they can be tested on their own.
 */
import type { DateFlag, DateSource, DuplicateGroupSummary, DuplicateRules, GroupBy, KeepRule, ReviewCounts, ReviewQueue, TakenDate, TimeShift } from "../api/types";

export const QUEUES: { key: ReviewQueue; label: string; why: string }[] = [
  { key: "quick_review", label: "Quick review", why: "These dates are probably right. A quick look settles each group." },
  { key: "needs_review", label: "Needs review", why: "These photos have no reliable date of their own. Each group shares the same clue, so one decision settles all of it." },
  { key: "problems", label: "Problems", why: "Two dates contradict each other. Photos from the same camera usually need the same correction." },
  { key: "no_idea", label: "No idea", why: "Nothing says when these were taken. Type a day, a month or a year, or say there is no date." },
  { key: "before_1900", label: "Before 1900", why: "A date before 1900 always needs a person to say it is right." },
  { key: "spot_check", label: "Spot-check", why: "A few photos approved at import, picked at random, to check the dates are right." },
];

export const GROUP_BY: { key: GroupBy; label: string }[] = [
  { key: "folder", label: "Folder" },
  { key: "camera_batch", label: "Camera" },
  { key: "tag_or_album", label: "Tag or album" },
  { key: "import_session", label: "Import" },
  { key: "time", label: "Same few hours" },
];

export const GROUP_BY_WORDS: Record<GroupBy, string> = {
  folder: "Folder",
  camera_batch: "Camera batch",
  tag_or_album: "Tag or album",
  import_session: "Import",
  duplicate_group: "Copies",
  time: "Same few hours",
};

export const FLAG_WORDS: Record<DateFlag, string> = {
  midnight: "Exactly midnight",
  lone_date: "Only one clue",
  batch_stamped_time: "Same time on many photos",
  stale_sidecar: "Old notes file",
  sidecar_date_from_modified: "Notes file date is when it was saved",
  unset_clock: "Date/time never set",
  impossible_date: "Impossible date",
  outlier: "Far from the others",
};

export function plural(n: number, one: string, many = `${one}s`): string {
  return `${n.toLocaleString("en-GB")} ${n === 1 ? one : many}`;
}

export function queueCount(counts: ReviewCounts | null, q: ReviewQueue): number | null {
  return counts ? counts[q] : null;
}

const PARTS: [keyof TimeShift, string][] = [
  ["years", "year"],
  ["months", "month"],
  ["days", "day"],
  ["hours", "hour"],
  ["minutes", "minute"],
  ["seconds", "second"],
];

/** "Move forward 9 years, 5 months and 13 days" or "Move back 1 hour". */
export function shiftWords(shift: TimeShift): string {
  const parts = PARTS.filter(([k]) => shift[k]).map(([k, w]) => [shift[k] as number, w] as const);
  if (!parts.length) return "Keep the dates";
  const back = parts[0][0] < 0;
  const words = parts.map(([n, w]) => plural(Math.abs(n), w));
  const list = words.length === 1 ? words[0] : `${words.slice(0, -1).join(", ")} and ${words[words.length - 1]}`;
  return `Move ${back ? "back" : "forward"} ${list}`;
}

const KEEP_WORDS: Record<KeepRule, string> = {
  largest: "Larger one kept",
  best_quality: "Same size. Kept: best quality file",
  camera_date: "Same size. Kept: has the camera's date",
  most_details: "Same size. Kept: has the most details",
  preferred_folder: "Same size. Kept: from your preferred folder",
  sharpest: "Kept: the sharpest",
  operator: "Kept: your choice",
};

export function keepWords(g: Pick<DuplicateGroupSummary, "keep_rule" | "photos">): string {
  if (g.keep_rule === "largest" && g.photos.length > 2) return "Largest one kept";
  return KEEP_WORDS[g.keep_rule];
}

/** What settling one group fills in: "Fills in 11 blank details", "Adds 2 folders", or "Nothing to fill in". */
export function fillWords(g: Pick<DuplicateGroupSummary, "blanks_filled" | "folders_added">): string {
  const bits: string[] = [];
  if (g.blanks_filled) bits.push(`fills in ${plural(g.blanks_filled, "blank detail")}`);
  if (g.folders_added) bits.push(`adds ${plural(g.folders_added, "folder")}`);
  if (!bits.length) return "Nothing to fill in";
  const s = bits.join(", ");
  return s[0].toUpperCase() + s.slice(1);
}

export function differWords(differences: string[]): string {
  if (!differences.length) return "Needs your choice";
  return `Not the same: ${differences.join(", ").toLowerCase()}`;
}

export const SAME_PICTURE: { key: DuplicateRules["same_picture"]; label: string; why: string }[] = [
  { key: "exact", label: "Exact", why: "Only the same file, or exactly the same picture." },
  { key: "normal", label: "Normal", why: "Also copies that were made smaller or saved again at a lower quality." },
  { key: "loose", label: "Loose", why: "Also small crops and colour changes. You always decide those yourself." },
];

export const TIE_WORDS: Record<DuplicateRules["tie_order"][number], string> = {
  best_quality: "Best quality file",
  camera_date: "Has the camera's date",
  most_details: "Has the most details",
  preferred_folder: "Comes from your preferred folder",
};

export function rulesCountWords(nothing: number, need: number): string {
  return `${plural(nothing, "group")} can be settled together, ${need.toLocaleString("en-GB")} need${need === 1 ? "s" : ""} you`;
}

/**
 * The sidebar's Needs review lists (Spec 3 system filters, or the names the boards give them) and
 * what each opens in the Needs review view: a date list, or another view.
 */
export type ReviewList = { kind: "queue"; queue: ReviewQueue } | { kind: "duplicates" } | { kind: "sidecars" } | { kind: "other"; label: string };

const LIST_BY_LABEL: Record<string, ReviewList> = {
  "quick review": { kind: "queue", queue: "quick_review" },
  "level 2 dates": { kind: "queue", queue: "quick_review" },
  "needs review": { kind: "queue", queue: "needs_review" },
  "level 3 dates": { kind: "queue", queue: "needs_review" },
  problems: { kind: "queue", queue: "problems" },
  "level 4 dates": { kind: "queue", queue: "problems" },
  "dates that look wrong": { kind: "queue", queue: "problems" },
  "no idea": { kind: "queue", queue: "no_idea" },
  "level 5 dates": { kind: "queue", queue: "no_idea" },
  "before 1900": { kind: "queue", queue: "before_1900" },
  "spot-check": { kind: "queue", queue: "spot_check" },
  duplicates: { kind: "duplicates" },
  "notes files disagree": { kind: "sidecars" },
  "places disagree": { kind: "other", label: "Places disagree" },
  "similar photos": { kind: "other", label: "Similar photos" },
  "underwater check": { kind: "other", label: "Underwater check" },
};

export function listForLabel(label: string): ReviewList | null {
  return LIST_BY_LABEL[label.trim().toLowerCase()] ?? null;
}

/** The tab's words: "Needs review", "Needs review: Problems", "Needs review: Duplicates". */
export function tabWords(list: ReviewList): string {
  if (list.kind === "queue") return list.queue === "needs_review" ? "Needs review" : `Needs review: ${QUEUES.find((q) => q.key === list.queue)?.label}`;
  if (list.kind === "duplicates") return "Needs review: Duplicates";
  if (list.kind === "sidecars") return "Needs review: Notes files disagree";
  return `Needs review: ${list.label}`;
}

const SHORT_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** Under a thumbnail: "1987", "Aug 1987", "14 Jun 2019", "14 Jun 2019, 10:02" or "No date yet". */
export function shortDate(t: TakenDate | null | undefined): string {
  if (!t) return "No date yet";
  const m = /^(\d{4})(?:-(\d\d))?(?:-(\d\d))?(?:T(\d\d:\d\d))?/.exec(t.value);
  if (!m) return t.value;
  const [, y, mo, d, hm] = m;
  if (t.precision === "year" || !mo) return y;
  const month = SHORT_MONTHS[Number(mo) - 1] ?? mo;
  if (t.precision === "month" || !d) return `${month} ${y}`;
  const day = `${Number(d)} ${month} ${y}`;
  return t.precision === "time" && hm ? `${day}, ${hm}` : day;
}

const SOURCE_WORDS: Record<DateSource, string> = {
  camera: "Camera date",
  iptc: "Written by a program",
  xmp: "Notes file",
  video: "Video date",
  gps: "GPS time",
  sidecar: "Notes file",
  filename: "The file name",
  folder: "Folder name",
  neighbours: "Photos taken around it",
  os: "File dates",
  operator: "Your date",
};

/** Where a suggested date comes from, and how exact it is: "Folder name, year only". */
export function sourceWords(t: TakenDate): string {
  const exact = t.precision === "year" ? ", year only" : t.precision === "month" ? ", month only" : "";
  return `${SOURCE_WORDS[t.source] ?? "Found in the photo"}${exact}`;
}

/** "Move forward 9 years", and the hours and minutes as a clock: "… 13 days and 9:50". */
export function shiftShort(shift: TimeShift): string {
  const hm = (shift.hours ?? 0) * 60 + (shift.minutes ?? 0);
  if (!hm || shift.seconds) return shiftWords(shift);
  const days = shiftWords({ years: shift.years, months: shift.months, days: shift.days });
  const clock = `${Math.floor(Math.abs(hm) / 60)}:${String(Math.abs(hm) % 60).padStart(2, "0")}`;
  if (days === "Keep the dates") return `Move ${hm < 0 ? "back" : "forward"} ${clock}`;
  return days.includes(" and ") ? `${days.replace(" and ", ", ")} and ${clock}` : `${days} and ${clock}`;
}

/** The right-hand words of a date found: how much it counts, Taken before this (a limit), or Clash. */
export function foundVerdict(row: { is_conflict: boolean; role: string; points: number | null }): { text: string; bad: boolean } {
  if (row.is_conflict) return { text: "Clash", bad: true };
  if (row.role === "limit") return { text: "Taken before this", bad: false };
  if (row.role === "ignored") return { text: "Not used", bad: false };
  return { text: row.points === null ? "" : `${Math.round(row.points)} points`, bad: false };
}
