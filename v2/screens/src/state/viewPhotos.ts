/**
 * Every photo of the view shown, for Ctrl+A: the engine is asked for all of them, so photos in closed groups and
 * in groups not scrolled to yet are chosen too (the grid itself loads a group only when it comes into sight).
 * Their summaries are kept (photoStore), so what is said about the chosen photos ("3 of 10 already have a title")
 * counts every one of them. A thousand photos a page: 8,000 photos take about a quarter of a second.
 */
import { call } from "../api/client";
import type { Filter, PhotoSummary, SortKey } from "../api/types";
import { PAGE_MAX } from "./groupIds";
import { photoStore } from "./photoStore";

export async function viewPhotoIds(filter: Filter | null, sort: SortKey[] | null): Promise<number[]> {
  const photos: PhotoSummary[] = [];
  let cursor: string | null = null;
  do {
    const page: { items: PhotoSummary[]; next_cursor: string } = await call("filters/list_photos", { filter, sort, cursor, page_size: PAGE_MAX });
    photos.push(...page.items);
    cursor = page.next_cursor || null;
  } while (cursor);
  photoStore.put(photos);
  return [...new Set(photos.map((p) => p.photo_id))];
}
