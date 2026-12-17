/**
 * Plain words for the storage roots on Settings › Archive and disks: what each kind of disk is
 * for and what its status means. No code names reach the screen.
 */
import type { RootKind, RootStatus, StorageRoot } from "../api/types";
import { sizeWords } from "../import/words";

export const KIND_WORDS: Record<RootKind, { name: string; note: string }> = {
  archive: { name: "Archive disk", note: "Holds the photos. Archive disks are filled in order, each up to its fill limit." },
  video: { name: "Video disk", note: "Holds the videos when videos are kept on their own disks." },
  prior_revision: {
    name: "Prior revisions",
    note: "Keeps the earlier file of a photo when a new one replaces it (turned for good, a better copy, a checked-in edit). Unless another place was chosen, it is a folder beside the archive folder, on the same disk.",
  },
  delete_vault: {
    name: "Delete vault",
    note: "Holds deleted photos until the vault is emptied, so a delete can be undone. Unless another place was chosen, it is a folder beside the archive folder, on the same disk.",
  },
  backup: { name: "Backup disk", note: "Where backups of the archive are written." },
  album: { name: "Album copies", note: "Made by an album export." },
  export: { name: "Export folder", note: "Made by an export or check-out." },
  source: { name: "Import source", note: "Made in the Import window." },
};

/** The kinds this page can add; the others are made by what uses them. */
export const ADDABLE: RootKind[] = ["archive", "video", "prior_revision", "delete_vault", "backup"];

/** The delete vault and prior revisions: always there once there is an archive, moved with a place chooser (CC-026). */
export const isSpecial = (kind: RootKind): kind is "delete_vault" | "prior_revision" => kind === "delete_vault" || kind === "prior_revision";

/** The last part of a folder path as typed or picked: "Photos" from "/media/disk/Photos/". */
export function folderName(path: string): string {
  return path.trim().replace(/[\\/]+$/, "").split(/[\\/]/).pop() ?? "";
}

/** Archive and video disks have a fill order and a fill limit. */
export const isFilled = (kind: RootKind): boolean => kind === "archive" || kind === "video";

export const STATUS_WORDS: Record<RootStatus, string> = {
  active: "In use",
  full: "Full: keeps its years, takes no new ones",
  retired: "Retired: used for nothing new",
};

export function statusWords(r: StorageRoot): string {
  if (!r.located_here) return "Not found on this computer";
  return STATUS_WORDS[r.status];
}

export function whereWords(r: StorageRoot): string {
  if (!r.located_here) return "Not found on this computer";
  return r.volume_label ? `On this computer, disk ${r.volume_label}` : "On this computer";
}

export function spaceWords(r: StorageRoot): string {
  if (r.used_bytes === null && r.free_bytes === null) return r.located_here ? "Cannot be read right now" : "Unknown until it is found";
  const parts = [r.used_bytes !== null ? `${sizeWords(r.used_bytes)} used` : "", r.free_bytes !== null ? `${sizeWords(r.free_bytes)} free` : ""];
  return parts.filter(Boolean).join(" · ");
}

export function yearsWords(r: StorageRoot): string {
  if (r.first_year === null) return "";
  return r.last_year === null || r.last_year === r.first_year ? `${r.first_year}` : `${r.first_year} to ${r.last_year}`;
}
