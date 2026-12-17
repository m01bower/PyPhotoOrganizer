/**
 * The album tree as the album screens see it: every album loaded once, and the album tree editor's
 * draft laid over it so the tree shows each waiting change before Write (Spec 7, Album tree editor).
 * The engine still decides every rule; this only draws what the draft will do.
 */
import { call } from "../api/client";
import { combineFilters, makeFilter } from "../api/filters";
import type { AlbumNode, DraftChange, Filter, Membership, Scope } from "../api/types";

export interface EdNode {
  /** The album ID as text, or "new:<seq>" for an album the draft creates. */
  ref: string;
  name: string;
  parentRef: string | null;
  membership: Membership;
  filterId: number | null;
  scope: Scope | null;
  writeTags: boolean;
  /** Group into sub-albums: up to 3 levels (filter albums). */
  groupBy: string[];
  /** The suggestion filter (hand-picked albums); undefined when the tree list does not say (get_album does). */
  suggestFilterId?: number | null;
  isProtected: boolean;
  isPinned: boolean;
  exportEnabled: boolean;
  count: number;
  order: number;
  isNew: boolean;
  deleted: boolean;
  changed: boolean;
}

export const MEMBERSHIP_WORDS: Record<Membership, { title: string; note: string }> = {
  hand_picked: { title: "Hand-picked", note: "You add the photos" },
  filter: { title: "Filter", note: "A saved filter decides" },
  none: { title: "None", note: "Holds other albums only" },
};

export function fromNode(a: AlbumNode, order: number): EdNode {
  return {
    ref: String(a.album_id),
    name: a.name,
    parentRef: a.parent_id === null ? null : String(a.parent_id),
    membership: a.membership,
    filterId: a.filter_id,
    scope: a.scope,
    writeTags: a.write_tags,
    groupBy: a.group_by ?? [],
    isProtected: a.is_protected,
    isPinned: a.is_pinned,
    exportEnabled: a.export_enabled,
    count: a.photo_count,
    order,
    isNew: false,
    deleted: false,
    changed: false,
  };
}

/** Every album, depth first, in the operator's order (one call per level). */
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
      out.push(a);
      if (a.has_children) out.push(...(await loadAlbums(includeFilterAlbums, a.album_id)));
    }
    cursor = page.next_cursor || null;
  } while (cursor);
  return out;
}

const refOf = (v: unknown): string | null => (v === null || v === undefined ? null : String(v));

/** The tree after the draft's changes, in order. Deleted albums stay, marked, so the change shows. */
export function applyDraft(base: EdNode[], changes: DraftChange[]): EdNode[] {
  const nodes = new Map(base.map((n) => [n.ref, { ...n }]));
  const touch = (ref: string | null, f: (n: EdNode) => void) => {
    const n = ref === null ? undefined : nodes.get(ref);
    if (n) {
      f(n);
      n.changed = true;
    }
  };
  for (const c of changes) {
    const p = c.payload as Record<string, unknown>;
    switch (c.change_type) {
      case "create": {
        const parentRef = "parent_ref" in p ? refOf(p.parent_ref) : refOf(p.parent_id);
        nodes.set(`new:${c.seq}`, {
          ref: `new:${c.seq}`,
          name: String(p.name),
          parentRef,
          membership: (p.membership as Membership) ?? "hand_picked",
          filterId: (p.filter_id as number) ?? null,
          scope: (p.scope as Scope) ?? null,
          writeTags: (p.membership ?? "hand_picked") === "hand_picked" || !!p.write_tags,
          groupBy: (p.group_by as string[]) ?? [],
          suggestFilterId: (p.suggest_filter_id as number) ?? null,
          isProtected: false,
          isPinned: false,
          exportEnabled: false,
          count: 0,
          order: typeof p.position === "number" ? p.position - 0.5 : Number.MAX_SAFE_INTEGER - 1000 + c.seq,
          isNew: true,
          deleted: false,
          changed: true,
        });
        break;
      }
      case "rename":
        touch(c.album_ref, (n) => (n.name = String(p.name)));
        break;
      case "move":
        touch(c.album_ref, (n) => {
          n.parentRef = refOf(p.parent_ref);
          n.order = typeof p.position === "number" ? p.position - 0.5 : Number.MAX_SAFE_INTEGER - 1000 + c.seq;
        });
        break;
      case "delete": {
        const gone = new Set([c.album_ref]);
        let grew = true;
        while (grew) {
          grew = false;
          for (const n of nodes.values()) {
            if (!gone.has(n.ref) && n.parentRef !== null && gone.has(n.parentRef)) {
              gone.add(n.ref);
              grew = true;
            }
          }
        }
        gone.forEach((r) => touch(r, (n) => (n.deleted = true)));
        break;
      }
      case "convert":
        touch(c.album_ref, (n) => {
          n.membership = p.membership as Membership;
          n.filterId = (p.filter_id as number) ?? null;
          n.scope = (p.scope as Scope) ?? null;
          if (n.membership === "hand_picked") n.writeTags = true;
          if (n.membership !== "filter") n.groupBy = [];
        });
        break;
      case "set_settings":
        touch(c.album_ref, (n) => {
          if ("name" in p) n.name = String(p.name);
          if ("filter_id" in p) n.filterId = p.filter_id as number;
          if ("scope" in p) n.scope = p.scope as Scope;
          if ("write_tags" in p) n.writeTags = !!p.write_tags;
          if ("group_by" in p) n.groupBy = (p.group_by as string[]) ?? [];
          if ("suggest_filter_id" in p) n.suggestFilterId = (p.suggest_filter_id as number | null) ?? null;
        });
        break;
      default:
        touch(c.album_ref, () => undefined);
    }
  }
  return [...nodes.values()];
}

export function childrenOf(nodes: EdNode[], parentRef: string | null): EdNode[] {
  return nodes.filter((n) => n.parentRef === parentRef).sort((a, b) => a.order - b.order);
}

/** The tree drawn top to bottom, leaving out what is under a folded album. */
export function visibleRows(nodes: EdNode[], folded: Set<string>): { node: EdNode; depth: number }[] {
  const out: { node: EdNode; depth: number }[] = [];
  const walk = (parent: string | null, depth: number) => {
    for (const n of childrenOf(nodes, parent)) {
      out.push({ node: n, depth });
      if (!folded.has(n.ref)) walk(n.ref, depth + 1);
    }
  };
  walk(null, 0);
  return out;
}

export function findNode(nodes: EdNode[], ref: string | null): EdNode | undefined {
  return ref === null ? undefined : nodes.find((n) => n.ref === ref);
}

/** The album and the albums above it, the album first. */
export function lineOf(nodes: EdNode[], ref: string | null): EdNode[] {
  const out: EdNode[] = [];
  let n = findNode(nodes, ref);
  while (n && out.length < 200) {
    out.push(n);
    n = findNode(nodes, n.parentRef);
  }
  return out;
}

export function pathWords(nodes: EdNode[], ref: string | null): string {
  return lineOf(nodes, ref)
    .reverse()
    .map((n) => n.name)
    .join(" › ");
}

/** True when `ref` is `ancestor` or sits anywhere below it. */
export function isWithin(nodes: EdNode[], ref: string | null, ancestor: string): boolean {
  return lineOf(nodes, ref).some((n) => n.ref === ancestor);
}

/** The protected album that stops a change to this album, if any (it, or one above it). */
export function protectedBy(nodes: EdNode[], ref: string | null): EdNode | undefined {
  return lineOf(nodes, ref).find((n) => n.isProtected);
}

/** A name not used by any other album, for "+ Album". */
export function freeName(nodes: EdNode[], base = "New album"): string {
  const used = new Set(nodes.filter((n) => !n.deleted).map((n) => n.name.toLowerCase()));
  if (!used.has(base.toLowerCase())) return base;
  for (let i = 2; ; i++) if (!used.has(`${base} ${i}`.toLowerCase())) return `${base} ${i}`;
}

// --- Where a filter album looks ------------------------------------------------------------

export interface ScopeOption {
  scope: Scope;
  title: string;
  note: string;
}

/** The choices for a filter album under this parent; at the top level only the whole archive. */
export function scopeOptions(parentName: string | null, topName: string | null): ScopeOption[] {
  const archive: ScopeOption = { scope: "archive", title: "The whole archive", note: "Every photo" };
  if (parentName === null) return [archive];
  return [
    { scope: "parent", title: "Within the parent", note: `Only photos of ${parentName}` },
    { scope: "album", title: "Within the whole album", note: `Anywhere in ${topName ?? parentName}` },
    archive,
  ];
}

export function inAlbum(albumId: number): Filter {
  return makeFilter([{ type: "rule", kind: "in_album", album_ids: [albumId], include_sub_albums: true }]);
}

/** How many photos the filter finds in each place it could look (counts before choosing). */
export async function scopeCounts(filter: Filter, parentId: number | null, topId: number | null): Promise<Partial<Record<Scope, number>>> {
  const count = async (f: Filter | null) => (f ? (await call("filters/preview_filter", { filter: f })).count : 0);
  const out: Partial<Record<Scope, number>> = { archive: await count(filter) };
  if (parentId !== null) out.parent = await count(combineFilters(filter, inAlbum(parentId)));
  if (topId !== null) out.album = await count(combineFilters(filter, inAlbum(topId)));
  return out;
}

export function photoWords(n: number): string {
  return `${n.toLocaleString()} photo${n === 1 ? "" : "s"}`;
}
