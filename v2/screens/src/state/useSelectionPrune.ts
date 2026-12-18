/**
 * The selection keeps only photos still in the view. After every load of the grid (a delete, a restore or
 * erase in Trash, an album removal, an import, a turn, a mark that takes a photo out of a filtered view) the
 * engine is asked which selected photos the view still holds, and the rest leave the selection, so
 * "N selected" counts only photos that are there and the selection bar hides when none is left.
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

/** `loading` is the grid's: each time a load ends, and each time `token` changes (a turn or mark that changed
 * photos without loading the grid again), the selection is checked against the view. */
export function useSelectionPrune(filter: Filter | null, loading: boolean, selection: Selection, setSelection: Dispatch<SetStateAction<Selection>>, token: unknown = 0, off = false): void {
  const now = useRef({ filter, selection });
  now.current = { filter, selection };
  useEffect(() => {
    if (loading || off) return;
    const { filter: f, selection: sel } = now.current;
    const ids = [...new Set([...sel.ids, ...(sel.focus !== null ? [sel.focus] : [])])];
    if (!ids.length) return;
    let live = true;
    goneFromView(f, ids).then(
      (gone) => live && gone.size > 0 && setSelection((s) => pruneSelection(s, gone)),
      () => undefined, // the engine could not answer: the selection stays as it is
    );
    return () => {
      live = false;
    };
  }, [loading, token, off, setSelection]);
}
