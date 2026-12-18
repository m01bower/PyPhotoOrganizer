/**
 * Crop for me (CC-028) in the edit view: the engine's suggested crops (edits/find_crop_suggestions)
 * put in the order the crop tool offers them, kept to the shape chosen, saved after the straighten,
 * and the live "corners" offer while the photo is straightened by hand.
 *
 * Every crop is in fractions of the crop tool's picture: the photo with every change but its crop,
 * straightened. That is how the engine draws a crop that comes after the straighten in the photo's
 * list, so a crop that sits before the straighten is taken out and added again at the end.
 *
 * A print found turned or seen at an angle is squared by a perspective crop (CC-049): a crop with the
 * print's four corners, saved on the photo with no straighten. The engine puts it first in the list and
 * takes the straighten off in the same step, so saving it is one call and one Undo. The crop tool still
 * shows a straightened photo straightened, the corners moved onto that picture (outlineOnPicture) and
 * back (pictureToPhoto) when saved.
 */
import { useEffect, useRef, useState } from "react";
import { call } from "../api/client";
import type { CropOrientation, CropShape, CropSuggestion, EditList } from "../api/types";
import { REST_MS } from "./usePreview";

/** The order offered: the print found first (a photo of a print is what it is for), then framing, then corners. */
const RANK: Record<CropSuggestion["kind"], number> = { border: 0, framing: 1, corners: 2 };

/** A box keeping this much of each side does nothing worth offering. */
const WHOLE = 0.995;

export const RATIO_OF: Partial<Record<CropShape, number>> = { square: 1, "4:3": 4 / 3, "3:2": 3 / 2, "7:5": 7 / 5, "16:9": 16 / 9 };

/** Whether the crop takes in (nearly) the whole picture. */
export function isWhole(c: { left: number; top: number; right: number; bottom: number }): boolean {
  return c.right - c.left >= WHOLE && c.bottom - c.top >= WHOLE;
}

/** The suggestions worth showing, best first: a corners crop that trims nothing is left out. */
export function ranked(list: CropSuggestion[]): CropSuggestion[] {
  return list.filter((s) => !(s.kind === "corners" && isWhole(s.crop))).sort((a, b) => RANK[a.kind] - RANK[b.kind]);
}

/**
 * The suggestions of the shape chosen in the crop tool, set to that shape. `ownRatio` is the crop
 * tool picture's width over height: a framing "as taken" is the chosen shape when they are the same.
 */
export function inShape(list: CropSuggestion[], shape: CropShape, orientation: CropOrientation, ownRatio: number): CropSuggestion[] {
  const r = RATIO_OF[shape];
  const wanted = r === undefined ? null : orientation === "tall" && shape !== "square" ? 1 / r : r;
  const sameAsOwn = wanted !== null && Math.abs(wanted - ownRatio) / ownRatio < 0.01;
  return ranked(list)
    .filter((s) => {
      const c = s.crop;
      if (c.shape === shape) return r === undefined || shape === "square" || c.orientation === orientation;
      return c.shape === "as_taken" && (shape === "as_taken" || sameAsOwn);
    })
    .map((s) => ({ ...s, crop: { ...s.crop, shape, orientation: shape === "as_taken" || shape === "square" || shape === "free" ? s.crop.orientation : orientation } }));
}

/**
 * Where the print's corners found by the engine (`print_corners`: fractions of the photo upright,
 * before any straighten) land on the crop tool's picture, straightened by `angle`, as fractions of it:
 * the same place the crop box is drawn. `ratio` is the crop tool picture's width over height (the
 * straighten keeps the photo's own shape, so it is the upright photo's too). The engine's own sums
 * (core/edits/_autocrop.py, Frame.to_frame): turned clockwise about the middle, then the middle part
 * kept by the straighten.
 */
export function outlineOnPicture(corners: number[][], angle: number | null, ratio: number): { x: number; y: number }[] {
  const w = ratio;
  const h = 1;
  const pts = corners.map(([x, y]) => ({ x: x * w, y: y * h }));
  if (!angle) return pts.map((p) => ({ x: p.x / w, y: p.y / h }));
  const { c, s, cw, ch } = straightenSums(angle, w, h);
  return pts.map(({ x, y }) => {
    const tx = w / 2 + (x - w / 2) * c - (y - h / 2) * s;
    const ty = h / 2 + (x - w / 2) * s + (y - h / 2) * c;
    return { x: (tx - (w - cw) / 2) / cw, y: (ty - (h - ch) / 2) / ch };
  });
}

/**
 * The other way: a point of the crop tool's picture straightened by `angle` (fractions of it), where it
 * is on the photo upright before the straighten (fractions of that). A perspective crop's corners are
 * saved on the photo upright (CC-049), so corners shown and dragged on the straightened picture are
 * saved through this.
 */
export function pictureToPhoto(p: { x: number; y: number }, angle: number | null, ratio: number): { x: number; y: number } {
  if (!angle) return { x: p.x, y: p.y };
  const w = ratio;
  const h = 1;
  const { c, s, cw, ch } = straightenSums(angle, w, h);
  const dx = p.x * cw + (w - cw) / 2 - w / 2;
  const dy = p.y * ch + (h - ch) / 2 - h / 2;
  return { x: (w / 2 + dx * c + dy * s) / w, y: (h / 2 - dx * s + dy * c) / h };
}

/** The straighten's turn and the size of the middle part it keeps (core/shared/edit_maths.straighten). */
function straightenSums(angle: number, w: number, h: number) {
  const a = (angle * Math.PI) / 180;
  const t = Math.abs(a);
  const scale = Math.min(w / (w * Math.cos(t) + h * Math.sin(t)), h / (w * Math.sin(t) + h * Math.cos(t)));
  return { c: Math.cos(a), s: Math.sin(a), cw: w * scale, ch: h * scale };
}

/** The notes about the print found that belong beside its outline: several prints. (A print seen at an
 * angle no longer has a note: it is squared by a perspective crop, CC-049.) */
export function printNotes(notes: string[]): string[] {
  return notes.filter((n) => /prints were found/i.test(n));
}

type Params = Record<string, unknown>;

/** Plain words for a straighten angle: "−2.5°". */
const degrees = (a: number) => `${a > 0 ? "+" : a < 0 ? "−" : ""}${Math.abs(Math.round(a * 10) / 10)}°`;
export { degrees as angleWords };

/**
 * Save a crop as the crop tool shows it: first the straighten (the angle that squares a print found), then the
 * crop, after the straighten in the photo's list. Several engine calls; each failure stops the rest.
 */
export async function saveCropAfterStraighten(photoId: number, crop: Params | null, angle: number | null): Promise<EditList> {
  let list = await call("edits/get_edits", { photo_id: photoId });
  const of = (kind: string) => list.edits.find((e) => e.kind === kind);
  const added = async (kind: "straighten" | "crop", params: Params) => {
    const out = await call("edits/add_edit", { photo_ids: [photoId], edit: { kind, params } });
    if (out.failed.length) throw new Error(out.failed[0].reason);
    return call("edits/get_edits", { photo_id: photoId });
  };
  if (angle !== null) {
    const st = of("straighten");
    const now = Number(st?.params.angle ?? 0);
    if (st && angle === 0) list = await call("edits/remove_edit", { photo_id: photoId, edit_id: st.edit_id });
    else if (st && now !== angle) list = await call("edits/update_edit", { photo_id: photoId, edit_id: st.edit_id, params: { angle } });
    else if (!st && angle !== 0) list = await added("straighten", { angle });
  }
  const old = of("crop");
  const st = of("straighten");
  if (crop === null) {
    if (old) list = await call("edits/remove_edit", { photo_id: photoId, edit_id: old.edit_id });
    return list;
  }
  if (old && (!st || old.position > st.position)) return call("edits/update_edit", { photo_id: photoId, edit_id: old.edit_id, params: crop });
  if (old) await call("edits/remove_edit", { photo_id: photoId, edit_id: old.edit_id }); // it sat before the straighten
  return added("crop", crop);
}

/** Save a perspective crop (CC-049): the photo's crop changed to it, or added; one call, one Undo step. */
export async function saveSquared(photoId: number, crop: Params): Promise<EditList> {
  const list = await call("edits/get_edits", { photo_id: photoId });
  const old = list.edits.find((e) => e.kind === "crop");
  if (old) return call("edits/update_edit", { photo_id: photoId, edit_id: old.edit_id, params: crop });
  const out = await call("edits/add_edit", { photo_ids: [photoId], edit: { kind: "crop", params: crop } });
  if (out.failed.length) throw new Error(out.failed[0].reason);
  return call("edits/get_edits", { photo_id: photoId });
}

export interface CornersOffer {
  angle: number;
  suggestion: CropSuggestion;
}

/**
 * The live "corners" offer while the straighten slider moves by hand on a photo cropped to another
 * shape than its own: the engine is asked once the slider has rested (REST_MS, as the picture is),
 * a newer ask makes an older answer be thrown away, and the last offer stays until the next arrives.
 * `shape` null: no offer (no crop, or the photo's own shape).
 */
export function useCornersOffer(photoId: number, angle: number, shape: { shape: CropShape; orientation: CropOrientation } | null, on: boolean): CornersOffer | null {
  const [offer, setOffer] = useState<CornersOffer | null>(null);
  const asked = useRef(0);
  const key = on && shape && angle !== 0 ? JSON.stringify([photoId, angle, shape.shape, shape.orientation]) : null;

  useEffect(() => {
    setOffer(null);
    asked.current++;
  }, [photoId]);

  useEffect(() => {
    if (key === null) {
      asked.current++;
      setOffer(null);
      return;
    }
    const mine = ++asked.current;
    const [pid, a, sh, or] = JSON.parse(key) as [number, number, CropShape, CropOrientation];
    const timer = setTimeout(() => {
      call("edits/find_crop_suggestions", { photo_id: pid, kinds: ["corners"], angle: a, shape: sh, orientation: or })
        .then((out) => {
          if (mine !== asked.current) return;
          const s = ranked(out.suggestions)[0];
          setOffer(s ? { angle: a, suggestion: s } : null);
        })
        .catch(() => mine === asked.current && setOffer(null));
    }, REST_MS);
    return () => clearTimeout(timer);
  }, [key]);

  return offer;
}
