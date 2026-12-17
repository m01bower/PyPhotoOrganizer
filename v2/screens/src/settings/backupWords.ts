/** Settings › Backup's words and timing, shared by the page, Restore… and the main window's reminder. */

/** How often a running backup, check or restore is asked how far it is (ms). */
export const BACKUP_POLL_MS = 2000;

/** "17 December 2026, 09:12" (this computer's time). */
export function dayWords(iso: string | null | undefined): string {
  if (!iso) return "never";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const day = d.toLocaleDateString("en-GB", {
    day: "numeric",
    month: "long",
    year: "numeric",
  });
  const time = d.toLocaleTimeString("en-GB", {
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
  return `${day}, ${time}`;
}

/** "about 19 hours", "about 3 minutes". */
export function durationWords(seconds: number): string {
  if (seconds < 90) return "about a minute";
  if (seconds < 5400) return `about ${Math.round(seconds / 60)} minutes`;
  if (seconds < 2 * 86400) return `about ${Math.round(seconds / 3600)} hours`;
  return `about ${Math.round(seconds / 86400)} days`;
}

/** The line a backup belongs to, in words: "Main line", or "Separate line, started 17 December 2026". */
export function lineWords(line: string): string {
  if (line === "main") return "Main line";
  const m = /^line-(\d{4})(\d{2})(\d{2})/.exec(line);
  if (!m) return "Separate line";
  const d = new Date(`${m[1]}-${m[2]}-${m[3]}T12:00:00`);
  return `Separate line, started ${d.toLocaleDateString("en-GB", { day: "numeric", month: "long", year: "numeric" })}`;
}

/** Sizes as the engine's backup words write them (1 GB = 1,000,000,000 bytes): "505.3 MB", "1.2 TB". */
export function bytesWords(n: number | null | undefined): string {
  if (n === null || n === undefined) return "";
  for (const [unit, step] of [
    ["TB", 1e12],
    ["GB", 1e9],
    ["MB", 1e6],
  ] as const)
    if (n >= step) return `${(n / step).toFixed(1)} ${unit}`;
  return `${Math.round(n / 1e3)} KB`;
}
