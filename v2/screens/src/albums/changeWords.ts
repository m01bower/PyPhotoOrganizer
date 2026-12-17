/**
 * Changes waiting, in the words of board AlbumChanges: what each draft change does ("“Best of”
 * looks the whole archive", "Move “My Homes” (2 albums) into Family", "Add 2 photos to “Lake
 * house”") and, when the engine reports no photo effect, what follows from it ("Its photos stay the
 * same", "The tag Albums › … is written into them"). The engine's own effect ("5 photos join (4 to
 * 9)") and any rule a change breaks are shown beside these words.
 */
import { GROUP_LEVEL_WORDS } from "../api/filters";
import type { DraftChange, GroupLevel, Membership, Scope } from "../api/types";
import { findNode, lineOf, pathWords, type EdNode } from "./tree";

export const SCOPE_WORDS: Record<Scope, string> = { parent: "within the parent", album: "within the whole album", archive: "the whole archive" };

const KIND_WORDS: Record<Membership, string> = { hand_picked: "a hand-picked album", filter: "a filter album", none: "an album that holds albums" };

const q = (s: string) => `“${s}”`;
const photos = (n: number) => `${n} photo${n === 1 ? "" : "s"}`;

export function levelWords(levels: string[]): string {
  return levels.map((l) => GROUP_LEVEL_WORDS[l as GroupLevel] ?? l).join(", then ");
}

export interface ChangeWords {
  title: string;
  /** Said when the engine reports no effect on photos. */
  fallback: string;
}

/**
 * @param nodes the tree after the whole draft (names as they will be)
 * @param base the tree as written (names before the draft)
 * @param filterName a saved filter's name by ID
 */
export function changeWords(c: DraftChange, nodes: EdNode[], base: EdNode[], filterName: (id: number) => string): ChangeWords {
  const p = c.payload as Record<string, unknown>;
  const ref = c.change_type === "create" ? `new:${c.seq}` : c.album_ref;
  const n = findNode(nodes, ref);
  const name = n?.name ?? "the album";
  const inWords = (parentRef: string | null) => (parentRef === null ? "at the top level" : `in ${pathWords(nodes, parentRef)}`);
  const tagWords = n && n.writeTags ? `The tag Albums › ${pathWords(nodes, n.ref)} is written into them` : "Shown in the app only";
  switch (c.change_type) {
    case "create":
      return { title: `New album ${q(name)} ${inWords(n?.parentRef ?? null)}`, fallback: "" };
    case "rename":
      return { title: `Rename ${q(findNode(base, ref)?.name ?? name)} to ${q(String(p.name))}`, fallback: "Its photos stay the same" };
    case "move": {
      const below = nodes.filter((x) => x.ref !== ref && lineOf(nodes, x.ref).some((a) => a.ref === ref)).length;
      const count = below ? ` (${below + 1} albums)` : "";
      const to = p.parent_ref === null || p.parent_ref === undefined ? "to the top level" : `into ${pathWords(nodes, String(p.parent_ref))}`;
      return { title: `Move ${q(name)}${count} ${to}`, fallback: "Its photos stay the same" };
    }
    case "delete":
      return { title: `Delete ${q(name)}`, fallback: "Its photos stay in the archive" };
    case "convert":
      return { title: `Make ${q(name)} ${KIND_WORDS[(p.membership as Membership) ?? "hand_picked"]}`, fallback: "" };
    case "set_settings": {
      const parts: string[] = [];
      if ("name" in p) parts.push(`Rename ${q(findNode(base, ref)?.name ?? name)} to ${q(String(p.name))}`);
      if ("scope" in p) parts.push(`${q(name)} looks ${SCOPE_WORDS[p.scope as Scope]}`);
      if ("filter_id" in p) parts.push(`${q(name)} uses the filter ${q(filterName(Number(p.filter_id)))}`);
      if ("write_tags" in p) parts.push(p.write_tags ? `${q(name)} writes its tags into the files` : `${q(name)} stops writing tags`);
      if ("group_by" in p) {
        const lv = (p.group_by as string[]) ?? [];
        parts.push(lv.length ? `Group ${q(name)} by ${levelWords(lv)}` : `${q(name)} is no longer grouped`);
      }
      if ("suggest_filter_id" in p)
        parts.push(p.suggest_filter_id === null ? `${q(name)} stops suggesting photos` : `${q(name)} suggests photos from ${q(filterName(Number(p.suggest_filter_id)))}`);
      return { title: parts.join("; ") || `Change ${q(name)}`, fallback: "write_tags" in p ? tagWords : "" };
    }
    case "add_photos":
      return { title: `Add ${photos(((p.photo_ids as number[]) ?? []).length)} to ${q(name)}`, fallback: tagWords };
    case "remove_photos":
      return { title: `Take ${photos(((p.photo_ids as number[]) ?? []).length)} out of ${q(name)}`, fallback: "They stay in the archive" };
    case "merge":
      return { title: `Merge ${q(name)} into ${q(findNode(nodes, String(p.into_ref))?.name ?? "another album")}`, fallback: "" };
    default:
      return { title: `Change the order of ${q(name)}`, fallback: "" };
  }
}
