/**
 * Every photo of one group of a grouped grid (a year, a month, a folder heading's tick box), however many:
 * the engine gives them a page at a time (at most PAGE_MAX each), and every page is fetched.
 */
import { call } from "../api/client";
import type { Filter, GroupLevel } from "../api/types";

/** The largest page the engine gives (core/contracts/paging.py). */
export const PAGE_MAX = 1000;

export async function groupPhotoIds(filter: Filter | null, groupBy: GroupLevel[], keys: string[]): Promise<number[]> {
  const ids: number[] = [];
  let cursor: string | null = null;
  do {
    const page: { items: number[]; next_cursor: string } = await call("filters/list_group_photo_ids", {
      filter,
      group_by: groupBy,
      groups: [keys],
      cursor,
      page_size: PAGE_MAX,
    });
    ids.push(...page.items);
    cursor = page.next_cursor || null;
  } while (cursor);
  return ids;
}
