/**
 * A tiny stand-in for the engine's web layer in component tests: answers POST /api/v1/<fn>
 * from handlers, records every call, and answers {code, message} errors like the real one.
 */
import { setFetch } from "../api/client";
import type { ApiKey, PhotoDetail, PhotoSummary } from "../api/types";

export type Handler = (params: Record<string, unknown>) => unknown;

export interface FakeEngine {
  calls: { fn: string; params: Record<string, unknown> }[];
  callsTo: (fn: ApiKey) => Record<string, unknown>[];
  on: (fn: ApiKey, h: Handler) => void;
  restore: () => void;
}

export class FakeError {
  constructor(
    public status: number,
    public code: string,
    public message: string,
    public details: Record<string, unknown> = {},
  ) {}
}

export function photo(id: number, extra: Partial<PhotoSummary> = {}): PhotoSummary {
  const day = 14 + Math.floor((id - 1) / 3);
  return {
    photo_id: id,
    file_name: `IMG_${1000 + id}.jpg`,
    media_kind: "photo",
    taken: { value: `2019-06-${day}T10:0${id % 10}:00`, precision: "time", source: "camera" },
    rating: 0,
    colour_label: null,
    favourite: false,
    red_x: false,
    review_status: null,
    date_level: 1,
    stage: "archived",
    thumbnail_version: 1,
    file_hash: `hash${id}`,
    has_issue: false,
    is_edited: false,
    stack_id: null,
    ...extra,
  };
}

export function detail(p: PhotoSummary, extra: Partial<PhotoDetail> = {}): PhotoDetail {
  return {
    summary: p,
    dates_found: [],
    date_score: 90,
    tags: ["Trips|Italy"],
    albums: [],
    place: { latitude: 43, longitude: 11, precision: "exact", method: "camera", country: "Italy", region: "Tuscany", city: "Siena" },
    original_folder: "D:/Cards/2019 Tuscany",
    also_found_in: [],
    session_id: "s1",
    camera: "Canon EOS 80D",
    lens: null,
    width: 4000,
    height: 3000,
    title: null,
    caption: null,
    edits: [],
    copies: [],
    issues: [],
    ...extra,
  };
}

const page = <T,>(items: T[]) => ({ items, next_cursor: "", total: items.length });

/** A library of `n` photos, three per day, with every call Photo Review makes at start answered. */
export function fakeEngine(n = 9): FakeEngine {
  const photos = new Map<number, PhotoSummary>();
  for (let i = 1; i <= n; i++) photos.set(i, photo(i));
  const handlers = new Map<string, Handler>();
  const calls: FakeEngine["calls"] = [];
  let tabs = [{ tab_id: 1, title: "All photos", node_ref: "library:all", filter: null, group_by: [], sort: [], selection: [], scroll_anchor: null, pinned: false, position: 0 }];

  const defaults: Record<string, Handler> = {
    "filters/list_viewer_tabs": () => page(tabs),
    "filters/create_viewer_tab": (p) => {
      const t = { ...tabs[0], ...(p.tab as object), tab_id: tabs.length + 1 };
      tabs = [...tabs, t];
      return t;
    },
    "filters/update_viewer_tab": (p) => {
      const t = tabs.find((x) => x.tab_id === p.tab_id)!;
      Object.assign(t, p.changes as object);
      return t;
    },
    "filters/get_node_filter": () => ({ version: 1, include_in_review: false, root: { type: "group", negate: false, items: [] } }),
    "filters/list_photos": () => page([...photos.values()]),
    "filters/list_photo_groups": () => ({ groups: page([]), photo_count: photos.size }),
    "filters/get_photo": (p) => detail(photos.get(p.photo_id as number)!),
    "filters/list_tree_nodes": () => page([{ node_ref: "library:all", label: "All photos", count: n, has_children: false }]),
    "filters/list_saved_filters": () => page([]),
    "filters/get_filter_bar_shortcuts": () => ({ shortcuts: ["rule:date_window", "section:marks", "rule:favourite", "rule:original_folder", "rule:issue"], is_default: true }),
    "filters/get_filter_defaults": () => ({ default_radius_m: 500, default_holiday_ids: [], default_group_by: [], immediate_write_limit: 50 }),
    "filters/preview_filter": () => ({ count: n, description: "Every photo" }),
    "checkout/list_checked_out_photos": () => [],
    "albums/list_albums": () => page([]),
    "albums/list_pinned_albums": () => page([]),
    "albums/list_photo_albums": () => [],
    "albums/list_album_targets": () => [],
    "ratings/list_tags": () => page([]),
    "ratings/toggle_favourite": (p) => {
      const ids = p.photo_ids as number[];
      const on = !ids.every((id) => photos.get(id)?.favourite);
      ids.forEach((id) => photos.set(id, { ...photos.get(id)!, favourite: on }));
      return { changed: ids.length, failed: [], action: on ? "added" : "removed" };
    },
    "ratings/toggle_red_x": (p) => {
      const ids = p.photo_ids as number[];
      const on = !ids.every((id) => photos.get(id)?.red_x);
      ids.forEach((id) => photos.set(id, { ...photos.get(id)!, red_x: on }));
      return { changed: ids.length, failed: [], action: on ? "added" : "removed" };
    },
    "ratings/set_rating": (p) => {
      const ids = p.photo_ids as number[];
      ids.forEach((id) => photos.set(id, { ...photos.get(id)!, rating: p.rating as number }));
      return { changed: ids.length, failed: [] };
    },
    "ratings/set_colour_label": (p) => ({ changed: (p.photo_ids as number[]).length, failed: [] }),
    "ratings/undo_last_apply": () => ({ changed: 1, failed: [] }),
    // The library's folders are set up (CC-059): no Setup screen first.
    "storage/get_setup": () => ({ needed: false, archived_files: n, base: "/home/you/Pictures/PyPhotoOrganizer", folders: [] }),
    // Every folder is where it was (CC-083): no "We can't find your folders" first.
    "storage/list_missing_folders": () => [],
    // The delete vault is ready (CC-026): Delete asks before moving anything.
    "storage/get_root_in_use": (p) => ({
      root: { root_id: p.kind === "delete_vault" ? 5 : 4, kind: p.kind, name: p.kind === "delete_vault" ? "Delete vault" : "Prior revisions", position: null, fill_limit_pct: null, status: "active", volume_label: null, located_here: true, used_bytes: 0, free_bytes: 0, first_year: null, last_year: null },
      created: false,
      folder_name: null,
      untidy: false,
    }),
  };

  const restore = setFetch(async (input, init) => {
    const fn = input.replace(/^\/api\/v1\//, "");
    const params = init?.body ? JSON.parse(String(init.body)) : {};
    calls.push({ fn, params });
    const h = handlers.get(fn) ?? defaults[fn];
    if (!h) {
      return new Response(JSON.stringify({ code: "NOT_BUILT", message: `${fn} is not in the fake engine`, details: {} }), { status: 501 });
    }
    try {
      return new Response(JSON.stringify(h(params) ?? null), { status: 200 });
    } catch (e) {
      if (e instanceof FakeError) {
        return new Response(JSON.stringify({ code: e.code, message: e.message, details: e.details }), { status: e.status });
      }
      throw e;
    }
  });

  return {
    calls,
    callsTo: (fn) => calls.filter((c) => c.fn === fn).map((c) => c.params),
    on: (fn, h) => handlers.set(fn, h),
    restore,
  };
}
