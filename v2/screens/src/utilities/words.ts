/** Plain words for the Utilities window: schedules, times and results. */
import type { JobStatus, Schedule, ScheduleSpec, Utility, UtilityKey } from "../api/types";

/** The engine's own names and descriptions that need plainer words on the screen. */
const PLAIN: Partial<Record<UtilityKey, { name?: string; description: string }>> = {
  purge_audit: { name: "Remove old change history", description: "Saves the record of changes older than a day you choose to a file, then removes it from the library. It runs only when you run it." },
  refresh_filter_albums: { name: "Refresh smart albums", description: "Works out again which photos your smart albums hold, for rules such as the last 30 days." },
  find_similar: { description: "Groups photos that look alike, such as bursts and near copies: in the whole archive, a range of dates, or the photos you chose." },
  backup_database: { description: "Backs up your whole library: the database and every photo, to the folder chosen in Settings › Backup." },
  rename_archive_files: { description: "Gives every file in the archive a name made the way Settings › General › File names says. It can be paused, and carries on after a restart." },
  refresh_all_exports: { description: "Brings every exported album up to date. It runs only when you run it, because you load the export folder by hand." },
  location_suggestions: { description: "Suggests where photos were taken, from photos taken close in time, recorded tracks and place words." },
};
export function plainUtility(u: Utility): Utility {
  return { ...u, ...PLAIN[u.utility] };
}

export const DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const SHORT = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

export function ordinal(n: number): string {
  const s = n % 100 >= 11 && n % 100 <= 13 ? "th" : (["th", "st", "nd", "rd"][n % 10] ?? "th");
  return `${n}${s}`;
}

/** "Every night at 02:00", "Every Sunday at 02:00", "Mon, Wed and Fri at 22:30", "The 1st of each month at 02:00". */
export function scheduleWords(s: Pick<ScheduleSpec, "days" | "day_of_month" | "time_of_day" | "enabled">): string {
  const at = ` at ${s.time_of_day}`;
  let when: string;
  if (s.day_of_month != null) when = `The ${ordinal(s.day_of_month)} of each month`;
  else if (s.days.length === 7) when = "Every night";
  else if (s.days.length === 5 && [0, 1, 2, 3, 4].every((d) => s.days.includes(d))) when = "Every weekday";
  else if (s.days.length === 1) when = `Every ${DAY_NAMES[s.days[0]]}`;
  else {
    const names = [...s.days].sort().map((d) => SHORT[d]);
    when = `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
  }
  return `${when}${at}${s.enabled ? "" : " (off)"}`;
}

/** The schedule line of a utility: its schedules, or "Only when you run it". */
export function schedulesLine(list: Schedule[]): string {
  if (!list.length) return "Only when you run it";
  return list.map((s) => scheduleWords(s)).join("; ");
}

/** "Sunday 8 Dec, 02:00" in local time; "Never" for none. */
export function when(iso: string | null | undefined): string {
  if (!iso) return "Never";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const day = d.toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "short" }).replace(",", "");
  const time = d.toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", hour12: false });
  return `${day}, ${time}`;
}

/** "3 h 12 min", "4 min", "under a minute". */
export function duration(job: JobStatus): string | null {
  if (!job.started || !job.finished) return null;
  const mins = Math.round((Date.parse(job.finished) - Date.parse(job.started)) / 60000);
  if (mins < 1) return "under a minute";
  return mins >= 60 ? `${Math.floor(mins / 60)} h ${mins % 60} min` : `${mins} min`;
}

export const ACTIVE_STATES = ["queued", "running", "cancelling"];

/** The result of a finished run in a few words, and whether it is a warning. */
export function resultWords(job: JobStatus | null): { text: string; tone: "fine" | "warn" | "plain" } {
  if (!job) return { text: "—", tone: "plain" };
  const problems = job.errors.length;
  switch (job.state) {
    case "queued":
      return { text: "Waiting to start", tone: "plain" };
    case "running":
      return { text: "Running now", tone: "plain" };
    case "paused":
      return { text: "Paused; Resume carries on where it stopped", tone: "plain" };
    case "cancelling":
      return { text: "Stopping", tone: "plain" };
    case "cancelled":
      return { text: "Stopped before the end", tone: "warn" };
    case "interrupted":
      return { text: "Cut off by a restart", tone: "warn" };
    case "failed":
      return { text: `Failed: ${job.errors[0]?.reason ?? "see the job's log"}`, tone: "warn" };
    default: {
      // Check my library (CC-079): its report, not its file count
      const findings = Array.isArray(job.result?.findings) ? (job.result.findings as unknown[]).length : null;
      if (findings != null)
        return findings ? { text: `${findings.toLocaleString()} thing${findings === 1 ? "" : "s"} to look at`, tone: "warn" } : { text: "All good", tone: "fine" };
      const changed = typeof job.result?.changed === "number" ? (job.result.changed as number) : null;
      const checked = typeof job.result?.checked === "number" ? (job.result.checked as number) : null;
      if (checked != null && !changed) {
        const fine = `${Math.max(0, checked - problems).toLocaleString()} file${checked - problems === 1 ? "" : "s"} fine`;
        return problems ? { text: `${fine}, ${problems.toLocaleString()} problem${problems === 1 ? "" : "s"}`, tone: "warn" } : { text: fine, tone: "fine" };
      }
      const groups = typeof job.result?.groups_found === "number" ? (job.result.groups_found as number) : null;
      if (groups != null && !problems)
        return { text: groups ? `${groups.toLocaleString()} new group${groups === 1 ? "" : "s"} of similar photos found` : "No new similar photos found", tone: "fine" };
      const suggested = typeof job.result?.suggested === "number" ? (job.result.suggested as number) : null;
      if (suggested != null && !problems)
        return { text: suggested ? `${suggested.toLocaleString()} position${suggested === 1 ? "" : "s"} suggested; they wait in Location review` : "No new positions suggested", tone: "fine" };
      const done = changed != null ? `${changed.toLocaleString()} done` : "Finished";
      if (problems) return { text: `${done}, ${problems.toLocaleString()} problem${problems === 1 ? "" : "s"}`, tone: "warn" };
      return { text: done, tone: "fine" };
    }
  }
}

/** Check a time typed as HH:MM. */
export function isTime(t: string): boolean {
  return /^([01]\d|2[0-3]):[0-5]\d$/.test(t);
}

/** A problem a run found, split into the file it is about and what is wrong:
 * "2019/06/a.jpg is missing" gives ["2019/06/a.jpg", "Missing"]. No file named: [null, reason]. */
export function problemParts(reason: string): [string | null, string] {
  const m = /^(\S[^:]*?\.[A-Za-z0-9]{2,5})(?::\s*|\s+(?:is\s+)?)(.+)$/.exec(reason);
  if (!m) return [null, reason];
  return [m[1], m[2].charAt(0).toUpperCase() + m[2].slice(1)];
}
