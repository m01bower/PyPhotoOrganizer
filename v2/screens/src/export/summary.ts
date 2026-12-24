/**
 * The Export dialog's preview in short (CC-048): one line per outcome with how many photos it is
 * about, instead of the same lines again for every photo. The engine counts over every photo
 * (`images`, `notes`); a photo's own lines (shown under "Show each photo") are only what the summary
 * does not already say for all of them. Photos are named by their file names, never by number.
 */
import type { ExportItemPreview, ExportMode, ExportPicture, ExportPreview, PhotoSummary } from "../api/types";
import type { SelectionKinds } from "./picture";
import { IMAGE_WORDS, plural } from "./words";

/** The engine's photo notes (core/checkout/_export.py plan), said for many photos at once. */
export const NOTE = {
  original: "The original picture goes out, without the edits made in the app",
  notDrawable: "The edits cannot be drawn into this kind of file; it goes out as it is",
  mylio: "Mylio may rewrite this sidecar on its next sync; correct it through Mylio if so",
  chooseXmp: "Choose the XMP sidecar format to send the archive's knowledge with this file",
  waiting: "The date is waiting for review, so it goes out as it was imported",
};

/** The same notes under one photo, where the engine's own words are not plain. */
const ONE_PHOTO: Record<string, string> = {
  [NOTE.mylio]: "This photo's notes file came from Mylio, which may rewrite it on its next sync; correct it through Mylio if so",
  [NOTE.chooseXmp]: "Tick Notes file beside each photo to send this photo's dates, tags and ratings with it",
};

export interface Line {
  key: string;
  text: string;
  warn?: boolean;
}

type Action = ExportItemPreview["image_action"];

const one = (n: number, single: string, many: string) => (n === 1 ? single : many);

/** "4 photos go out as their original files, …" for each way a picture goes out. */
function imageLine(action: Action, n: number, mode: ExportMode): string {
  const who = `${plural(n, "photo")} ${one(n, "goes", "go")} out`;
  const enriched = mode === "enriched";
  switch (action) {
    case "copy_with_metadata":
      return `${who} as ${one(n, "its original file", "their original files")}, with the app's dates, tags and ratings written in.`;
    case "copy":
      return enriched
        ? `${who} as ${one(n, "its original file", "their original files")}, unchanged; the app's dates, tags and ratings go in a notes file (.xmp) beside ${one(n, "it", "each")}.`
        : `${who} as ${one(n, "its original file", "their original files")}, exactly as in the archive.`;
    case "copy_edited":
      return `${who} as you see ${one(n, "it", "them")} in the app, with ${one(n, "its", "their")} edits drawn in.`;
    case "copy_raw_untouched":
      return `${plural(n, "RAW file")} ${one(n, "goes", "go")} out untouched${enriched ? "; the app's dates, tags and ratings go in a notes file (.xmp) beside each" : ""}.`;
  }
}

function noteLine(text: string, n: number, all: number): Line {
  switch (text) {
    case NOTE.original:
      return { key: text, warn: true, text: `${n.toLocaleString()} of them ${one(n, "has", "have")} edits in the app; the edits do not go out.` };
    case NOTE.waiting:
      return { key: text, text: one(n, "1 date is still waiting for review, so it goes out as it was imported.", `${n.toLocaleString()} dates are still waiting for review, so they go out as they were imported.`) };
    case NOTE.notDrawable:
      return { key: text, warn: true, text: `${plural(n, "photo")} ${one(n, "has edits that cannot be drawn into its kind of file; it goes", "have edits that cannot be drawn into their kind of file; they go")} out as ${one(n, "it is", "they are")}.` };
    case NOTE.mylio:
      return { key: text, warn: true, text: `${plural(n, "notes file")} came from Mylio, which may rewrite ${one(n, "it", "them")} on its next sync; correct ${one(n, "it", "them")} through Mylio if so.` };
    case NOTE.chooseXmp:
      return { key: text, warn: true, text: `${plural(n, "photo")} can carry the dates, tags and ratings only in a notes file beside them: tick Notes file beside each photo to send it.` };
    default:
      return { key: text, warn: true, text: n === all ? `${text}.` : `${text} (${plural(n, "photo")}).` };
  }
}

/** How many photos go out each way, and each note with its count: from the engine, else counted in the sample. */
function counted(preview: ExportPreview): { images: [Action, number][]; notes: { text: string; photos: number }[] } {
  if (preview.images && preview.notes) return { images: Object.entries(preview.images) as [Action, number][], notes: preview.notes };
  const images = new Map<Action, number>();
  const notes = new Map<string, number>();
  for (const it of preview.sample) {
    images.set(it.image_action, (images.get(it.image_action) ?? 0) + 1);
    for (const w of new Set(it.warnings)) notes.set(w, (notes.get(w) ?? 0) + 1);
  }
  return { images: [...images], notes: [...notes].map(([text, photos]) => ({ text, photos })) };
}

const NOT_FOUND = /^photo (\d+) was not found$/;
const FAILED = /^photo (\d+): (.*)$/;

export interface SummaryInput {
  preview: ExportPreview;
  mode: ExportMode;
  picture: ExportPicture;
  kinds: SelectionKinds | null;
  /** The selection's photos, for their names. */
  photos: Map<number, PhotoSummary>;
}

/** The summary's lines, in order: how the pictures go out, then the notes, then the export's own warnings. */
export function summarise({ preview, mode, picture, kinds, photos }: SummaryInput): Line[] {
  const { images, notes } = counted(preview);
  const lines: Line[] = images
    .filter(([, n]) => n > 0)
    .sort((a, b) => b[1] - a[1])
    .map(([a, n]) => ({ key: `image-${a}`, text: imageLine(a, n, mode) }));
  // with the originals, the edits left out come right under how the pictures go out
  const ordered = [...notes].sort((a, b) => Number(b.text === NOTE.original) - Number(a.text === NOTE.original));
  for (const n of ordered) {
    if (n.text === NOTE.original && picture !== "original") continue;
    lines.push(noteLine(n.text, n.photos, preview.photos));
  }
  if (picture === "edited" && kinds && kinds.asIs > 0) {
    lines.push({
      key: "as-is",
      text: kinds.asIs === preview.photos
        ? `${kinds.asIs === 1 ? "This is a RAW file or video. It always goes" : "These are RAW files or videos. They always go"} out as they are, without edits drawn in.`
        : `${plural(kinds.asIs, "photo")} ${kinds.asIs === 1 ? "is a RAW file or video" : "are RAW files or videos"}. They always go out as they are, without edits drawn in.`,
    });
  }
  // the export's own warnings: never a photo's number, its name instead
  const gone: string[] = [];
  let goneUnnamed = 0;
  for (const w of preview.warnings) {
    const nf = NOT_FOUND.exec(w);
    const failed = FAILED.exec(w);
    if (nf) {
      const name = photos.get(Number(nf[1]))?.file_name;
      if (name) gone.push(name);
      else goneUnnamed++;
    } else if (failed) {
      const name = photos.get(Number(failed[1]))?.file_name;
      lines.push({ key: w, warn: true, text: `${name ?? "One photo"} cannot go: ${failed[2]}.` });
    } else {
      lines.push({ key: w, warn: true, text: /[.!?]$/.test(w) ? w : `${w}.` });
    }
  }
  if (gone.length) {
    lines.push({ key: "gone", warn: true, text: `${gone.join(", ")} ${gone.length === 1 ? "is" : "are"} no longer in the archive and left out.` });
  }
  if (goneUnnamed) {
    lines.push({
      key: "gone-unnamed", warn: true,
      text: `${plural(goneUnnamed, "selected photo")} ${goneUnnamed === 1 ? "is" : "are"} no longer in the archive and left out.`,
    });
  }
  return lines;
}

/** What one photo's line under "Show each photo" says beyond the summary: how it goes out (only when
 * the photos do not all go out the same way), and the notes not true of every photo. */
export function photoLines(item: ExportItemPreview, preview: ExportPreview, picture: ExportPicture): Line[] {
  const { images, notes } = counted(preview);
  const out: Line[] = [];
  if (images.filter(([, n]) => n > 0).length > 1) out.push({ key: "image", text: `${IMAGE_WORDS[item.image_action]}.` });
  for (const w of new Set(item.warnings)) {
    if (w === NOTE.original && picture !== "original") continue;
    const n = notes.find((x) => x.text === w)?.photos ?? 0;
    if (n < preview.photos) out.push({ key: w, text: `${ONE_PHOTO[w] ?? w}.`, warn: true }); // else said for every photo above
  }
  return out;
}
