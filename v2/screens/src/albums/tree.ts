/**
 * The album tree as the album screens see it (D-44): every album loaded once, in the operator's
 * order, depth first. The engine decides every rule; these only read the list.
 */
import { call } from "../api/client";
import { ALBUM_NAMES, makeFilter, ruleWords } from "../api/filters";
import type { AlbumNode, Filter, FilterRule, SortKey } from "../api/types";

/** Every album, depth first, in the operator's order (one call per level). Fills ALBUM_NAMES for the rule chips. */
export async function loadAlbums(includeFilterAlbums = true, parent: number | null = null): Promise<AlbumNode[]> {
  const out: AlbumNode[] = [];
  let cursor: string | null = null;
  do {
    const page: { items: AlbumNode[]; next_cursor: string } = await call("albums/list_albums", {
      parent_id: parent,
      include_filter_albums: includeFilterAlbums,
      cursor,
      page_size: 1000,
    });
    for (const a of page.items) {
      ALBUM_NAMES.set(a.album_id, a.name);
      out.push(a);
      if (a.has_children) out.push(...(await loadAlbums(includeFilterAlbums, a.album_id)));
    }
    cursor = page.next_cursor || null;
  } while (cursor);
  return out;
}

export function photoWords(n: number): string {
  return `${n.toLocaleString()} photo${n === 1 ? "" : "s"}`;
}

/** A name no album has yet, ignoring case: "Untitled album", then "Untitled album 2"... */
export function freeName(taken: string[], base: string): string {
  const lower = new Set(taken.map((t) => t.toLowerCase()));
  if (!lower.has(base.toLowerCase())) return base;
  for (let i = 2; ; i++) if (!lower.has(`${base} ${i}`.toLowerCase())) return `${base} ${i}`;
}

export function childrenOf(albums: AlbumNode[], parent: number | null): AlbumNode[] {
  return albums.filter((a) => a.parent_id === parent);
}

/** The albums with how deep each sits, top to bottom. */
export function treeRows(albums: AlbumNode[]): { album: AlbumNode; depth: number }[] {
  return albums.map((a) => ({ album: a, depth: a.path.length - 1 }));
}

/** Is `id` the album `ancestor` or somewhere inside it? */
export function isWithin(albums: AlbumNode[], id: number | null, ancestor: number): boolean {
  const byId = new Map(albums.map((a) => [a.album_id, a]));
  let at = id === null ? undefined : byId.get(id);
  for (let i = 0; at && i < 200; i++) {
    if (at.album_id === ancestor) return true;
    at = at.parent_id === null ? undefined : byId.get(at.parent_id);
  }
  return false;
}

/** Photos › All photos: every photo, those still in Needs review too (CC-010). The engine's
 * filters.get_node_filter("library:all"). */
export function allPhotosFilter(): Filter {
  return { ...makeFilter(), include_in_review: true };
}

/** Does a smart album's filter hold at least one rule? */
export const hasRules = (f: Filter | null | undefined): f is Filter => !!f && f.root.items.length > 0;

/** The photos an album view shows: a smart album's rules (with no rules yet, every photo, exactly as
 * All photos, D-47); a hand-picked album's own photos, or the photos of the albums inside it when it
 * holds only albums. */
export function albumPhotosFilter(a: { album_id: number; membership: string; photo_count: number; has_children: boolean }, rules: Filter | null): Filter {
  if (a.membership === "filter") return hasRules(rules) ? rules : allPhotosFilter();
  // Photos still in review are in the album too: the view shows them, as its count does (CC-021).
  return { ...makeFilter([{ type: "rule", kind: "in_album", album_ids: [a.album_id], include_sub_albums: a.photo_count === 0 && a.has_children }]), include_in_review: true };
}

/** The Sort choices of an album's photos (the album keeps its choice). */
export const SORTS: { key: string; words: string; sort: SortKey[] }[] = [
  { key: "newest", words: "Newest first", sort: [{ field: "date_taken", descending: true }] },
  { key: "taken", words: "Date taken", sort: [{ field: "date_taken", descending: false }] },
  { key: "rated", words: "Best rated first", sort: [{ field: "rating", descending: true }, { field: "date_taken", descending: true }] },
  { key: "name", words: "File name", sort: [{ field: "file_name", descending: false }] },
];

export function sortChoice(sort: SortKey[] | null | undefined, smart: boolean): (typeof SORTS)[number] {
  const found = SORTS.find((s) => JSON.stringify(s.sort) === JSON.stringify(sort ?? []));
  return found ?? SORTS.find((s) => s.key === (smart ? "newest" : "taken"))!;
}

/** One rule as the sentence of Save as smart album: "tagged Sunset", "taken June to August". */
function ruleHold(r: FilterRule): string {
  const w = ruleWords(r);
  const not = w.not ? "not " : "";
  switch (r.kind) {
    case "tag":
      return `${not}tagged ${w.value}`;
    case "date_window":
    case "years":
      return `${not}taken ${w.value.replace(/, any year$/, "")}`;
    case "rating":
      return `${not}rated ${w.value}`;
    case "in_album":
      return `${not}in ${w.value}`;
    case "favourite":
      return r.negate ? "not favourites" : "marked favourite";
    case "red_x":
      return r.negate ? "not marked Red X" : "marked Red X";
    case "has_place":
      return r.negate ? "with no place yet" : "with a place";
    case "gps_area":
      return `${not}taken in ${w.value}`;
    default:
      return `whose ${w.name.toLowerCase()} ${w.not ? "is not" : "is"} ${w.value}`;
  }
}

/** The rules as one sentence's parts, each to be shown in bold: ["tagged Sunset", "taken June to August"]. */
export function holdParts(f: Filter | null): string[] {
  if (!f) return [];
  return f.root.items.map((it) => (it.node.type === "rule" ? ruleHold(it.node) : "one of a group of rules"));
}
