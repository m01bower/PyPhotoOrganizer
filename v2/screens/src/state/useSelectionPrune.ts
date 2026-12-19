/**
 * The selection keeps only photos still in the view. After every load of the grid (a delete, a restore or
 * erase in Trash, an album removal, an import, a turn, a mark that takes a photo out of a filtered view) the
 * engine is asked which selected photos the view still holds, and the rest leave the selection, so
 * "N selected" counts only photos that are there and the details panel lets go when none is left.
 * The view is paged, so loaded rows cannot answer this: a selection may hold photos not drawn yet.
 */
import { useEffect, useRef, type Dispatch, type SetStateAction } from "react";
import { call } from "../api/client";
import { combineFilters, makeFilter } from "../api/filters";
import type { Filter } from "../api/types";
import { pruneSelection, type Selection } from "./selection";

const CHUNK = 500;

/** The selected photos (and focus) the view no longer holds. */
export async function goneFromView(filter: Filter | null, ids: number[]): Promise<Set<number>> {
  const here = new Set<number>();
  for (let i = 0; i < ids.length; i += CHUNK) {
    const part = ids.slice(i, i + CHUNK);
    const f = combineFilters(filter, makeFilter([{ type: "rule", kind: "photo_ids", photo_ids: part }]));
    const page = await call("filters/list_photos", { filter: f, page_size: part.length });
    page.items.forEach((p) => here.add(p.photo_id));
  }
  return new Set(ids.filter((id) => !here.has(id)));
}

/** The photo to show when every selected photo left the view: the next one after the photo that had the
 * focus in the order shown before, still in the view now; else the one before it. */
export function nextInView(before: number[], now: number[], focus: number | null, gone: Set<number>): number | null {
  const here = new Set(now);
  const at = focus === null ? -1 : before.indexOf(focus);
  if (at < 0) return null;
  const ok = (id: number) => here.has(id) && !gone.has(id);
  return before.slice(at + 1).find(ok) ?? before.slice(0, at).reverse().find(ok) ?? null;
}

/** `loading` is the grid's: each time a load ends, and each time `token` changes (a turn or mark that changed
 * photos without loading the grid again), the selection is checked against the view. With `order` (the grid's
 * photos in display order, or null when the selection should not move on), a selection that leaves the view
 * entirely moves on to the next photo. */
export function useSelectionPrune(filter: Filter | null, loading: boolean, selection: Selection, setSelection: Dispatch<SetStateAction<Selection>>, token: unknown = 0, off = false, order?: () => number[] | null): void {
  const now = useRef({ filter, selection, order });
  now.current = { filter, selection, order };
  const before = useRef<number[]>([]);
  useEffect(() => {
    // While the grid loads again it still shows the photos of before: their order says what comes next.
    if (loading) before.current = now.current.order?.() ?? [];
    if (loading || off) return;
    const { filter: f, selection: sel, order: shown } = now.current;
    const ids = [...new Set([...sel.ids, ...(sel.focus !== null ? [sel.focus] : [])])];
    if (!ids.length) return;
    // The order to step on from: the one before the load, or the grid's own when it still holds the focus.
    const drawn = shown?.() ?? [];
    const was = sel.focus !== null && before.current.includes(sel.focus) ? before.current : drawn;
    let live = true;
    goneFromView(f, ids).then(
      (gone) => {
        if (!live || !gone.size) return;
        setSelection((s) => {
          const left = pruneSelection(s, gone);
          const after = shown?.();
          if (left.ids.size || left.focus !== null || !after) return left;
          const next = nextInView(was, after, s.focus, gone);
          return next === null ? left : { ids: new Set([next]), anchor: next, focus: next };
        });
      },
      () => undefined, // the engine could not answer: the selection stays as it is
    );
    return () => {
      live = false;
    };
  }, [loading, token, off, setSelection]);
}
