/**
 * The crop box's handles in the crop tool: what dragging (or nudging with the arrow keys) one of
 * them does to the box. Every box is in fractions of the crop tool's picture (0..1).
 *
 * - "move" (inside the box): the whole box moves, kept on the picture.
 * - a corner ("tl", "tr", "bl", "br"): the corner goes where the pointer is; the opposite corner
 *   stays put. A fixed shape keeps its shape.
 * - a side ("t", "b", "l", "r"): only that side moves; the opposite side stays put. A fixed shape
 *   keeps its shape by changing the other two sides about the box's middle.
 */

export type Handle = "move" | "tl" | "tr" | "bl" | "br" | "t" | "b" | "l" | "r";
export const CORNERS: Handle[] = ["tl", "tr", "bl", "br"];
export const SIDES: Handle[] = ["t", "r", "b", "l"];

export const HANDLE_WORDS: Record<Handle, string> = {
  move: "The crop box",
  tl: "Top left corner",
  tr: "Top right corner",
  bl: "Bottom left corner",
  br: "Bottom right corner",
  t: "Top side",
  b: "Bottom side",
  l: "Left side",
  r: "Right side",
};

export interface Box {
  left: number;
  top: number;
  right: number;
  bottom: number;
}

interface Point {
  x: number;
  y: number;
}

const MIN = 0.02;
const clamp = (n: number, lo = 0, hi = 1) => Math.min(hi, Math.max(lo, n));

/** Where a handle is on the box (the point an arrow key moves). */
export function handlePoint(b: Box, h: Handle): Point {
  const cx = (b.left + b.right) / 2;
  const cy = (b.top + b.bottom) / 2;
  const x = h.includes("l") ? b.left : h.includes("r") ? b.right : cx;
  const y = h.includes("t") ? b.top : h.includes("b") ? b.bottom : cy;
  return h === "move" ? { x: cx, y: cy } : { x, y };
}

/**
 * The box after its handle was dragged: `from` is where the drag started, `to` where the pointer
 * is now (both fractions of the picture). `ratio` is the fixed shape's width over height in
 * fractions of the picture, or null for a free shape.
 */
export function dragBox<T extends Box>(s: T, h: Handle, from: Point, to: Point, ratio: number | null): T {
  const p = { x: clamp(to.x), y: clamp(to.y) };
  if (h === "move") {
    const w = s.right - s.left;
    const hh = s.bottom - s.top;
    const left = clamp(s.left + to.x - from.x, 0, 1 - w);
    const top = clamp(s.top + to.y - from.y, 0, 1 - hh);
    return { ...s, left, top, right: left + w, bottom: top + hh };
  }
  if (h === "l" || h === "r") {
    const ox = h === "l" ? s.right : s.left; // the side that stays put
    let w = Math.min(Math.max(MIN, Math.abs(p.x - ox)), h === "l" ? ox : 1 - ox);
    let { top, bottom } = s;
    if (ratio !== null) {
      const cy = (s.top + s.bottom) / 2;
      let hh = w / ratio;
      const most = 2 * Math.min(cy, 1 - cy);
      if (hh > most) {
        hh = most;
        w = hh * ratio;
      }
      top = cy - hh / 2;
      bottom = cy + hh / 2;
    }
    const left = h === "l" ? ox - w : ox;
    return { ...s, left: clamp(left), right: clamp(left + w), top: clamp(top), bottom: clamp(bottom) };
  }
  if (h === "t" || h === "b") {
    const oy = h === "t" ? s.bottom : s.top;
    let hh = Math.min(Math.max(MIN, Math.abs(p.y - oy)), h === "t" ? oy : 1 - oy);
    let { left, right } = s;
    if (ratio !== null) {
      const cx = (s.left + s.right) / 2;
      let w = hh * ratio;
      const most = 2 * Math.min(cx, 1 - cx);
      if (w > most) {
        w = most;
        hh = w / ratio;
      }
      left = cx - w / 2;
      right = cx + w / 2;
    }
    const top = h === "t" ? oy - hh : oy;
    return { ...s, top: clamp(top), bottom: clamp(top + hh), left: clamp(left), right: clamp(right) };
  }
  // a corner
  const ox = h.includes("l") ? s.right : s.left; // the corner that stays put
  const oy = h.includes("t") ? s.bottom : s.top;
  let w = Math.max(MIN, Math.abs(p.x - ox));
  let hh = Math.max(MIN, Math.abs(p.y - oy));
  const roomX = h.includes("l") ? ox : 1 - ox;
  const roomY = h.includes("t") ? oy : 1 - oy;
  if (ratio !== null) {
    hh = w / ratio;
    if (hh > roomY) {
      hh = roomY;
      w = hh * ratio;
    }
    if (w > roomX) {
      w = roomX;
      hh = w / ratio;
    }
  }
  const left = h.includes("l") ? ox - w : ox;
  const top = h.includes("t") ? oy - hh : oy;
  return { ...s, left: clamp(left), top: clamp(top), right: clamp(left + w), bottom: clamp(top + hh) };
}

/** The box after an arrow key moved the chosen handle by (dx, dy), in fractions of the picture. */
export function nudgeBox<T extends Box>(s: T, h: Handle, dx: number, dy: number, ratio: number | null): T {
  const at = handlePoint(s, h);
  // a side moves only across itself
  const mx = h === "t" || h === "b" ? 0 : dx;
  const my = h === "l" || h === "r" ? 0 : dy;
  return dragBox(s, h, at, { x: at.x + mx, y: at.y + my }, ratio);
}

/**
 * Where the loupe goes in the stage: centred on the pointer, so it is right where the eye already
 * is; its cross is the point under the pointer, magnified. Near an edge of the stage it shifts just
 * enough to stay whole ("shifted"). `at` and `room` are in the stage's pixels; left and top are the
 * loupe's top left corner.
 */
export function loupePlace(at: Point, room: { w: number; h: number }, size: number): { left: number; top: number; place: "pointer" | "shifted" } {
  const keep = (v: number, most: number) => Math.round(Math.min(Math.max(v, 0), Math.max(0, most)));
  const left = keep(at.x - size / 2, room.w - size);
  const top = keep(at.y - size / 2, room.h - size);
  const centred = Math.abs(left - (at.x - size / 2)) < 1 && Math.abs(top - (at.y - size / 2)) < 1;
  return { left, top, place: centred ? "pointer" : "shifted" };
}
