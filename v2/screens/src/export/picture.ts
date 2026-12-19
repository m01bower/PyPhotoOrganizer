/**
 * The Export dialog's picture choice (CC-029): photos as the app shows them, with every edit drawn
 * ("edited", the default), or the archive's original files ("original"). The last choice is kept in
 * this browser, like the sidecar types are kept for every export. What the selection holds is counted
 * from the photos' grid details: photos with edits (drawn, or left out with the originals) and RAW
 * files and videos, which always go out as they are.
 */
import { call } from "../api/client";
import { makeFilter } from "../api/filters";
import type { ExportPicture, PhotoSummary } from "../api/types";

const PICTURE_KEY = "pyphoto.exportPicture";
const UPRIGHT_KEY = "pyphoto.exportUpright";

/** The same file kinds the engine copies as they are (core/checkout/_export.py RAW and WRITABLE). */
const RAW = new Set([".cr2", ".cr3", ".crw", ".nef", ".nrw", ".arw", ".srf", ".sr2", ".dng", ".orf", ".rw2", ".raf", ".pef",
  ".srw", ".x3f", ".3fr", ".iiq", ".rwl", ".erf", ".mrw", ".kdc", ".dcr"]);
const DRAWABLE = new Set([".jpg", ".jpeg", ".heic", ".heif", ".tif", ".tiff", ".png", ".webp"]);

export const PICTURE_WORDS: Record<ExportPicture, string> = {
  edited: "Photos as you see them (with your edits)",
  original: "The original files, without edits",
};

export function readPicture(): ExportPicture {
  try {
    return localStorage.getItem(PICTURE_KEY) === "original" ? "original" : "edited";
  } catch {
    return "edited";
  }
}

export function keepPicture(p: ExportPicture): void {
  try {
    localStorage.setItem(PICTURE_KEY, p);
  } catch {
    /* private mode: the choice lasts this visit */
  }
}

/** Turn photos upright for old photo frames (CC-080): off unless it was ticked last time. */
export function readUpright(): boolean {
  try {
    return localStorage.getItem(UPRIGHT_KEY) === "1";
  } catch {
    return false;
  }
}

export function keepUpright(on: boolean): void {
  try {
    localStorage.setItem(UPRIGHT_KEY, on ? "1" : "0");
  } catch {
    /* private mode: the choice lasts this visit */
  }
}

export interface SelectionKinds {
  /** Photos with edits made in the app that can be drawn into the copy. */
  edited: number;
  /** RAW files and videos: always sent as they are. */
  asIs: number;
}

function ext(name: string): string {
  const dot = name.lastIndexOf(".");
  return dot < 0 ? "" : name.slice(dot).toLowerCase();
}

export function kindsOf(photos: PhotoSummary[]): SelectionKinds {
  let edited = 0;
  let asIs = 0;
  for (const p of photos) {
    const e = ext(p.file_name);
    if (p.media_kind === "video" || RAW.has(e)) asIs++;
    else if (p.is_edited && DRAWABLE.has(e)) edited++;
  }
  return { edited, asIs };
}

const CHUNK = 1000;

/** Counts the selection's edited photos and its RAW files and videos, a thousand photos per call. */
export async function countKinds(ids: number[]): Promise<SelectionKinds> {
  return (await readSelection(ids)).kinds;
}

/** The selection's photos (their names and thumbnails for the preview) and what they hold. */
export async function readSelection(ids: number[]): Promise<{ kinds: SelectionKinds; photos: Map<number, PhotoSummary> }> {
  const all: PhotoSummary[] = [];
  for (let i = 0; i < ids.length; i += CHUNK) {
    const part = ids.slice(i, i + CHUNK);
    const filter = { ...makeFilter([{ type: "rule", kind: "photo_ids", photo_ids: part }]), include_in_review: true };
    const page = await call("filters/list_photos", { filter, page_size: part.length });
    all.push(...page.items);
  }
  return { kinds: kindsOf(all), photos: new Map(all.map((p) => [p.photo_id, p])) };
}
