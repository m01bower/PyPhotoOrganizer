/**
 * Exported copies coming back through an import (CC-080). Every copy the app exports carries a hidden
 * note naming its photo and this library; an import that finds it files the copy with its photo, never as
 * a new photo. A copy changed in another program since is offered as a new version of the photo
 * (checkout/approve_new_version, the same path as bringing back a checked-out copy).
 */
import { call } from "../api/client";
import type { ExportedKind } from "../api/types";

export const EXPORTED_RESULT: Record<ExportedKind, string> = {
  exported_copy: "Your exported copy",
  edited_elsewhere: "Edited elsewhere",
  new_version: "Kept as a new version",
};

export const EXPORTED_WHY: Record<ExportedKind, string> = {
  exported_copy: "A copy exported from this library. It stays with its photo and is not added again.",
  edited_elsewhere:
    "A copy exported from this library and changed in another program since. Keep it as a new version of the photo, or leave it.",
  new_version: "It is now the photo's picture. The one before is kept with the photo's earlier versions.",
};

/** Why Undo cannot take it back. */
export const VERSION_FINAL = "the picture before is kept with the photo's earlier versions.";

export const KEEP_VERSION = "Keep as a new version of this photo";

/** Keep one exported copy, edited elsewhere, as its photo's new version; the words to show, or throws. */
export async function keepAsNewVersion(fileId: number): Promise<string> {
  const r = await call("checkout/approve_new_version", { file_ids: [fileId] });
  if (r.failed.length) throw new Error(r.failed[0].reason ?? "It could not be kept as a new version.");
  return "Kept as the photo's new version. The picture before is kept with its earlier versions.";
}
