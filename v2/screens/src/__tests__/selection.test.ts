import { describe, expect, it } from "vitest";
import { EMPTY_SELECTION, clickSelect, moveFocus, targetIds } from "../state/selection";

const order = [1, 2, 3, 4, 5, 6];

describe("selection", () => {
  it("click selects one, Ctrl+click adds and removes, Shift+click selects a range", () => {
    let s = clickSelect(EMPTY_SELECTION, 2, order);
    expect([...s.ids]).toEqual([2]);
    s = clickSelect(s, 5, order, { ctrl: true });
    expect([...s.ids].sort()).toEqual([2, 5]);
    s = clickSelect(s, 5, order, { ctrl: true });
    expect([...s.ids]).toEqual([2]);
    s = clickSelect(clickSelect(EMPTY_SELECTION, 2, order), 4, order, { shift: true });
    expect([...s.ids].sort()).toEqual([2, 3, 4]);
    expect(s.focus).toBe(4);
  });

  it("arrow keys move the focus, clamped to the ends", () => {
    let s = moveFocus(EMPTY_SELECTION, order, 1);
    expect(s.focus).toBe(1);
    s = moveFocus(s, order, 3);
    expect(s.focus).toBe(4);
    s = moveFocus(s, order, 10);
    expect(s.focus).toBe(6);
    s = moveFocus(s, order, -2, true);
    expect([...s.ids].sort()).toEqual([4, 5, 6]);
  });

  it("acts on the selection, or the focused photo", () => {
    expect(targetIds(EMPTY_SELECTION)).toEqual([]);
    expect(targetIds({ ids: new Set(), anchor: null, focus: 3 })).toEqual([3]);
  });
});
