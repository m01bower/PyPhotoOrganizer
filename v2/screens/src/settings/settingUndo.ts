/**
 * The undo steps of the Settings pages (CC-102, owner 26 Dec 2026): each setting's name as the page shows it, its
 * values in words and how its old value is sent back. Used by useSetting (parts.tsx): "Shots taken within 20
 * minutes → 10 minutes".
 */
import { call } from "../api/client";
import type { ArchiveSettings, AuditReminder, ImportSettings, ImportSpeed, PhotoFilterSettings, SimilarSettings, ThumbnailCacheInfo } from "../api/types";
import { HOW_ALIKE_STOPS, nearestStop } from "../similar/words";
import { plainValue, type SettingUndo } from "./parts";

export function secondsWords(s: number): string {
  if (s < 60) return `${s} second${s === 1 ? "" : "s"}`;
  const m = Math.round(s / 60);
  return `${m} minute${m === 1 ? "" : "s"}`;
}

const SIMILAR_NAMES: Record<string, string> = {
  on_import: "Find similar photos after each import",
  time_window_seconds: "Shots taken within",
  threshold_bits: "How alike",
};

export const SIMILAR_UNDO: SettingUndo<SimilarSettings> = {
  name: (k) => SIMILAR_NAMES[k],
  words: (k, v) =>
    k === "time_window_seconds" ? secondsWords(Number(v)) : k === "threshold_bits" ? HOW_ALIKE_STOPS[nearestStop(Number(v))].words : plainValue(v),
  restore: (old) => call("similar/update_similar_settings", { changes: old as Partial<SimilarSettings> }),
};

const FILTER_NAMES: Record<string, string> = {
  enabled: "Leave out small pictures",
  min_file_size: "Smallest file",
  min_width: "Smallest width",
  min_height: "Smallest height",
  smallest_square: "Squares smaller than",
  excluded_name_patterns: "Names left out",
  camera_overrides_size: "A camera's photo is always imported",
  require_exif: "Only photos with camera details",
};

export const PHOTO_FILTER_UNDO: SettingUndo<PhotoFilterSettings> = {
  name: (k) => FILTER_NAMES[k],
  words: (k, v) => (k === "min_file_size" ? `${Math.round(Number(v) / 1024)} KB` : ["min_width", "min_height", "smallest_square"].includes(k) ? `${v} pixels` : plainValue(v)),
  restore: (old) => call("copies/update_photo_filter_settings", { changes: old as Partial<PhotoFilterSettings> }),
};

const SPEED_WORDS: Record<ImportSpeed, string> = { background: "in the background", normal: "normal", full: "full speed" };
const IMPORT_NAMES: Record<string, string> = {
  import_speed: "Import speed",
  file_endings: "Photo and video file endings",
  sidecar_extensions: "Companion file endings",
  skipped_folder_names: "Folders skipped",
};

export const IMPORT_UNDO: SettingUndo<ImportSettings> = {
  name: (k) => IMPORT_NAMES[k],
  words: (k, v) => (k === "import_speed" ? SPEED_WORDS[v as ImportSpeed] ?? String(v) : plainValue(v)),
  restore: async (old) => {
    const o = old as Partial<ImportSettings>;
    if (o.import_speed) await call("imports/set_import_speed", { speed: o.import_speed });
    if (o.file_endings) await call("imports/set_file_endings", { endings: o.file_endings });
    if (o.sidecar_extensions) await call("imports/set_sidecar_extensions", { endings: o.sidecar_extensions });
    if (o.skipped_folder_names) await call("imports/set_skipped_folder_names", { names: o.skipped_folder_names });
    return call("imports/get_import_settings", {});
  },
};

/** A plain number setting: its name and unit, and the call that sets it. */
export function numberUndo(name: string, unit: (n: number) => string, set: (n: number) => Promise<number>): SettingUndo<number> {
  return { name: () => name, words: (_k, v) => unit(Number(v)), restore: (old) => set(Number(old)) };
}

export const SPOT_UNDO = numberUndo("Spot check", (n) => (n ? `one in ${n}` : "off"), (rate) => call("review/set_spot_check_rate", { rate }));

const ARCHIVE_NAMES: Record<string, string> = {
  organization_template: "Folder pattern",
  map_download_detail: "Download detail for places in my photos",
  map_online_detail: "Load detail online for other places",
  neighbour_window_minutes: "Time apart",
  neighbour_distance_m: "Distance",
  rotate_pixels: "Turn the picture itself",
  new_album_export_default: "New albums get export settings",
  album_copies_mode: "Album copies",
};

export const ARCHIVE_UNDO: SettingUndo<ArchiveSettings> = {
  name: (k) => ARCHIVE_NAMES[k],
  words: (k, v) => (k === "neighbour_window_minutes" ? `${v} minutes` : k === "neighbour_distance_m" ? `${v} metres` : k === "album_copies_mode" ? (v === "live" ? "live" : "snapshot") : plainValue(v)),
  restore: (old) => call("settings/update_archive_settings", { changes: old as Partial<ArchiveSettings> }),
};

export const CACHE_UNDO: SettingUndo<ThumbnailCacheInfo> = {
  name: (k) => (k === "limit_mb" ? "Thumbnail cache limit" : undefined),
  words: (_k, v) => `${v} MB`,
  restore: (old) => call("images/set_thumbnail_cache_limit", { limit_mb: Number((old as Partial<ThumbnailCacheInfo>).limit_mb) }),
};

export const REMINDER_UNDO: SettingUndo<AuditReminder> = {
  name: (k) => (k === "years" ? "Remind about the change history after" : undefined),
  words: (_k, v) => `${v} year${Number(v) === 1 ? "" : "s"}`,
  restore: (old) => call("audit/set_audit_reminder_years", { years: Number((old as Partial<AuditReminder>).years) }),
};

export const DIVE_UNDO = numberUndo("Gap between dives", (n) => `${n} minutes`, (minutes) => call("underwater/set_dive_gap", { minutes }));

export const FORMATS_UNDO: SettingUndo<string[]> = {
  name: () => "Companion files",
  restore: (old) => call("checkout/set_sidecar_formats", { formats: old as string[] }),
};
