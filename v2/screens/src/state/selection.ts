/**
 * Grid selection (Spec 7, Keys): click selects one, Ctrl+click adds or removes one,
 * Shift+click selects the range from the last clicked photo. Arrow keys move the focus.
 */
export interface Selection {
  ids: Set<number>;
  anchor: number | null;
  focus: number | null;
  /** Every photo of the view is chosen (Ctrl+A), so every group heading is ticked, closed groups and groups not
   * loaded yet too. Any other choice makes a selection without it. */
  every?: boolean;
}

export const EMPTY_SELECTION: Selection = { ids: new Set(), anchor: null, focus: null };

export interface Modifiers {
  shift?: boolean;
  ctrl?: boolean;
}

export function clickSelect(sel: Selection, id: number, order: number[], mods: Modifiers = {}): Selection {
  if (mods.shift && sel.anchor !== null) {
    const a = order.indexOf(sel.anchor);
    const b = order.indexOf(id);
    if (a >= 0 && b >= 0) {
      const [lo, hi] = a < b ? [a, b] : [b, a];
      const ids = new Set(mods.ctrl ? sel.ids : []);
      for (let i = lo; i <= hi; i++) ids.add(order[i]);
      return { ids, anchor: sel.anchor, focus: id };
    }
  }
  if (mods.ctrl) {
    const ids = new Set(sel.ids);
    if (ids.has(id)) ids.delete(id);
    else ids.add(id);
    return { ids, anchor: id, focus: id };
  }
  return { ids: new Set([id]), anchor: id, focus: id };
}

/** Move by `step` places in display order; with shift, extend the range from the anchor. */
export function moveFocus(sel: Selection, order: number[], step: number, shift = false): Selection {
  if (!order.length) return sel;
  const at = sel.focus === null ? -1 : order.indexOf(sel.focus);
  let next = at < 0 ? 0 : at + step;
  next = Math.max(0, Math.min(order.length - 1, next));
  const id = order[next];
  if (shift) return clickSelect({ ...sel, anchor: sel.anchor ?? sel.focus ?? id }, id, order, { shift: true });
  return { ids: new Set([id]), anchor: id, focus: id };
}

export function selectMany(ids: number[], add: Selection | null = null): Selection {
  const set = new Set(add ? add.ids : []);
  ids.forEach((i) => set.add(i));
  const last = ids.length ? ids[ids.length - 1] : null;
  return { ids: set, anchor: ids[0] ?? null, focus: last };
}

/** Ctrl+A: every photo of the view. The photo in focus stays in focus, so the grid stays where it is. */
export function selectEvery(ids: number[], before: Selection): Selection {
  const set = new Set(ids);
  const focus = before.focus !== null && set.has(before.focus) ? before.focus : null;
  return { ids: set, anchor: focus ?? ids[0] ?? null, focus, every: ids.length > 0 };
}

/** The photos an action applies to: the selection, or the focused photo. */
export function targetIds(sel: Selection): number[] {
  if (sel.ids.size) return [...sel.ids];
  return sel.focus !== null ? [sel.focus] : [];
}

/** The selection without the photos that are gone from the view (deleted, restored, removed); the anchor and
 * focus go with them. Nothing left: no selection. */
export function pruneSelection(sel: Selection, gone: Set<number>): Selection {
  if (![...gone].some((id) => sel.ids.has(id) || sel.focus === id || sel.anchor === id)) return sel;
  const ids = new Set([...sel.ids].filter((id) => !gone.has(id)));
  const focus = sel.focus !== null && !gone.has(sel.focus) ? sel.focus : null;
  const anchor = sel.anchor !== null && !gone.has(sel.anchor) ? sel.anchor : null;
  if (!ids.size && focus === null) return EMPTY_SELECTION;
  return { ids, anchor, focus };
}
