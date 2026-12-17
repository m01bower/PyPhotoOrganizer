/**
 * The grid's data: group headings (filters.list_photo_groups) and each group's photos
 * (filters.list_photos with group_keys), fetched page by page as rows come into view.
 * Without grouping there is one group with no heading.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { call, callAll } from "../api/client";
import type { Filter, GroupLevel, PhotoGroup, SortKey } from "../api/types";
import { photoStore } from "./photoStore";

export const PAGE_SIZE = 200;

export interface GridGroup {
  key: string;
  keys: string[];
  label: string;
  level: number;
  count: number;
  /** Holds photos (the deepest level); a heading above it only holds sub-headings. */
  leaf: boolean;
  /** Day headings: the city most of its photos were taken in (CC-008). */
  place?: string | null;
}

export interface GroupPhotos {
  ids: number[];
  cursor: string | null;
  done: boolean;
  loading: boolean;
}

export interface GridData {
  groups: GridGroup[];
  total: number | null;
  loading: boolean;
  error: unknown;
  photosOf: (key: string) => GroupPhotos | undefined;
  /** Load more of a group until it holds `upTo` photos (or all). */
  ensure: (key: string, upTo: number) => void;
  /** Every loaded photo ID in display order. */
  order: () => number[];
  reload: () => void;
  version: number;
}

export function groupKey(keys: string[]): string {
  return keys.join("\u001f");
}

export function sortFor(newestFirst: boolean): SortKey[] | null {
  return newestFirst ? [{ field: "date_taken", descending: true }] : null;
}

/** sort, when given, is used instead of the date order newestFirst picks (the Albums tab's Sort). */
/** `none`: the view holds no photos by definition (a smart album with no rules yet, the cover wall):
 * nothing is asked of the engine and the grid is empty. */
export function useGridData(filter: Filter | null, groupBy: GroupLevel[], newestFirst: boolean, sort: SortKey[] | null = null, none = false): GridData {
  const [groups, setGroups] = useState<GridGroup[]>([]);
  const [total, setTotal] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<unknown>(null);
  const [version, setVersion] = useState(0);
  const [reloadToken, setReloadToken] = useState(0);
  const photos = useRef(new Map<string, GroupPhotos>());
  const generation = useRef(0);
  const query = useRef({ filter, groupBy, newestFirst, sort, none });
  query.current = { filter, groupBy, newestFirst, sort, none };
  const queryKey = JSON.stringify([filter, groupBy, newestFirst, sort, none]);

  const fetchPage = useCallback(async (key: string, keys: string[], gen: number) => {
    const entry = photos.current.get(key) ?? { ids: [], cursor: null, done: false, loading: false };
    if (entry.loading || entry.done) return;
    entry.loading = true;
    photos.current.set(key, entry);
    const q = query.current;
    if (q.none) {
      entry.done = true;
      entry.loading = false;
      setTotal(0);
      setGroups([{ key: "", keys: [], label: "", level: 0, count: 0, leaf: true }]);
      setVersion((v) => v + 1);
      return;
    }
    try {
      const page = await call("filters/list_photos", {
        filter: q.filter,
        group_by: q.groupBy.length ? q.groupBy : null,
        group_keys: q.groupBy.length ? keys : null,
        sort: q.sort ?? sortFor(q.newestFirst),
        cursor: entry.cursor,
        page_size: PAGE_SIZE,
      });
      if (gen !== generation.current) return;
      photoStore.put(page.items);
      entry.ids = entry.ids.concat(page.items.map((p) => p.photo_id));
      entry.cursor = page.next_cursor || null;
      entry.done = !page.next_cursor;
      if (!q.groupBy.length && page.total != null) {
        setTotal(page.total);
        setGroups([{ key: "", keys: [], label: "", level: 0, count: page.total, leaf: true }]);
      } else if (!q.groupBy.length && entry.done) {
        setTotal(entry.ids.length);
        setGroups([{ key: "", keys: [], label: "", level: 0, count: entry.ids.length, leaf: true }]);
      }
    } catch (e) {
      if (gen === generation.current) {
        entry.done = true;
        setError(e);
      }
    } finally {
      entry.loading = false;
      if (gen === generation.current) setVersion((v) => v + 1);
    }
  }, []);

  useEffect(() => {
    const gen = ++generation.current;
    photos.current = new Map();
    setLoading(true);
    setError(null);
    setGroups([]);
    setTotal(null);
    const { filter: f, groupBy: g, newestFirst: n } = query.current;
    (async () => {
      try {
        if (!g.length || query.current.none) {
          await fetchPage("", [], gen);
        } else {
          const res = await call("filters/list_photo_groups", { filter: f, group_by: g, newest_first: n, page_size: 1000 });
          let items: PhotoGroup[] = res.groups.items;
          if (res.groups.next_cursor) {
            const rest = await callAll<"filters/list_photo_groups", PhotoGroup>("filters/list_photo_groups", {
              filter: f,
              group_by: g,
              newest_first: n,
              cursor: res.groups.next_cursor,
            } as never);
            items = items.concat(rest);
          }
          if (gen !== generation.current) return;
          setTotal(res.photo_count);
          setGroups(
            items.map((x) => ({
              key: groupKey(x.keys),
              keys: x.keys,
              label: x.label,
              level: x.level,
              count: x.count,
              leaf: x.level >= g.length,
              place: x.place ?? null,
            })),
          );
        }
      } catch (e) {
        if (gen === generation.current) setError(e);
      } finally {
        if (gen === generation.current) setLoading(false);
      }
    })();
  }, [queryKey, reloadToken, fetchPage]);

  const ensure = useCallback(
    (key: string, upTo: number) => {
      const entry = photos.current.get(key);
      if (entry && (entry.done || entry.loading || entry.ids.length >= upTo)) return;
      const group = groups.find((g) => g.key === key);
      const keys = group ? group.keys : [];
      void fetchPage(key, keys, generation.current);
    },
    [groups, fetchPage],
  );

  const order = useCallback(() => {
    const out: number[] = [];
    for (const g of groups) {
      if (!g.leaf) continue;
      const entry = photos.current.get(g.key);
      if (entry) out.push(...entry.ids);
    }
    return out;
    // version: new photos loaded
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [groups, version]);

  const photosOf = useCallback((key: string) => photos.current.get(key), []);
  const reload = useCallback(() => setReloadToken((t) => t + 1), []);

  return { groups, total, loading, error, photosOf, ensure, order, reload, version };
}
