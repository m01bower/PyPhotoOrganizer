/** Plain words for the export and check-out screens (Spec 3, Export, check-out and check-in). */
import type { CheckInOutcome, CheckOutStatus, ExportItemPreview, SidecarAction } from "../api/types";

export const IMAGE_WORDS: Record<ExportItemPreview["image_action"], string> = {
  copy: "Copied as it is",
  copy_with_metadata: "Copied, with the app's dates, tags and ratings written in",
  copy_edited: "Copied with its edits, as shown in the app",
  copy_raw_untouched: "RAW copied untouched",
};

export const SIDECAR_WORDS: Record<SidecarAction["action"], string> = {
  updated: "updated with the app's dates, tags and ratings",
  copied_unchanged: "copied unchanged",
  companion_xmp: "new .xmp beside it",
  not_exported: "not exported",
};

export const FORMAT_WORDS: Record<string, string> = {
  xmp: "Notes file beside each photo, for other programs (Lightroom, Bridge, darktable, digiKam, Mylio)",
  aae: "Notes file for Apple Photos",
  dop: "Notes file for DxO PhotoLab",
  cos: "Notes file for Capture One",
  on1: "Notes file for ON1",
  pp3: "Notes file for RawTherapee",
};
export const FORMATS = Object.keys(FORMAT_WORDS);

/** What goes out with the pictures: the engine's "enriched" and "original". */
export const MODE_WORDS: Record<"enriched" | "original", string> = { enriched: "With the app's details", original: "As imported" };

export const STATUSES: CheckOutStatus[] = ["Out", "In review", "Returned changed", "Returned unchanged", "Accepted"];

export const OUTCOME_WORDS: Record<CheckInOutcome, string> = {
  unchanged: "Came back unchanged",
  edit_settings_only: "Only edit settings changed",
  metadata_changed: "Dates, keywords, rating or place changed",
  pixels_changed: "The picture was edited",
  conflict: "The archive copy also changed while it was out",
};

/** "14 Jun 2019, 10:08" from an ISO time. */
export function when(iso: string | null): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleString(undefined, { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
}

export function plural(n: number, one: string, many = `${one}s`): string {
  return `${n.toLocaleString()} ${n === 1 ? one : many}`;
}
