/**
 * Compare on a selection (the C key, the selection bar, right-click with 2+ selected): any photos,
 * in a stack or not, side by side. The engine's merge view needs a stack, so the compare view is
 * built here from each photo's details (filters.get_photo): the same columns and rows, with nothing
 * filled in or merged. Apply moves the photos marked to delete to the delete vault (the Delete flow,
 * one Undo); the kept photos stay exactly as they are.
 */
import type { MergeView, PhotoDetail } from "../api/types";

const LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ";

export function letterAt(i: number): string {
  return i < LETTERS.length ? LETTERS[i] : `${LETTERS[Math.floor(i / LETTERS.length) - 1]}${LETTERS[i % LETTERS.length]}`;
}

const FIELDS: [string, string, (d: PhotoDetail) => string | null][] = [
  ["taken", "Date taken", (d) => d.summary.taken?.value ?? null],
  ["size", "Size", (d) => (d.width && d.height ? `${d.width} x ${d.height}` : null)],
  ["camera", "Camera", (d) => d.camera],
  ["rating", "Stars", (d) => (d.summary.rating ? String(d.summary.rating) : null)],
  ["favourite", "Favourite", (d) => (d.summary.favourite ? "Favourite" : null)],
  ["tags", "Tags", (d) => (d.tags.length ? d.tags.join(", ") : null)],
  ["place", "Place", (d) => (d.place ? [d.place.city, d.place.region, d.place.country].filter(Boolean).join(", ") || null : null)],
  ["title", "Title", (d) => d.title],
  ["caption", "Caption", (d) => d.caption],
  ["folder", "Came from", (d) => d.original_folder],
];

/** The compare view of a selection: one column per photo, in the order given. */
export function selectionView(details: PhotoDetail[]): MergeView {
  const columns = details.map((d, i) => ({
    source: `photo:${d.summary.photo_id}`,
    letter: letterAt(i),
    photo: d.summary,
    width: d.width,
    height: d.height,
    file_bytes: null,
    sharpness: null,
    original_folder: d.original_folder,
  }));
  const rows = FIELDS.map(([field, label, get]) => {
    const values = details.map((d, i) => ({ source: columns[i].source, value: get(d) }));
    return { field, label, values, differs: new Set(values.map((v) => v.value ?? "")).size > 1 };
  });
  return {
    kind: "similar_group",
    target_id: 0,
    columns,
    suggestion: null,
    kept_photo_ids: [],
    to_vault: [],
    rows,
    filled_in: [],
    still_blank: [],
    differences: [],
    came_from: { kept_folder: null, added_folders: [] },
    other_details: { filled_in: 0, staying: 0, blank_everywhere: 0, not_copied: 0, kept_on_record: 0, fields: [] },
    poorer_picture: null,
    choices_needed: 0,
    can_finish: true,
  };
}
