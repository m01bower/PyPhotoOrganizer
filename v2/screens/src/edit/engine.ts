/**
 * The edit screens' ways to the engine beyond single calls: pictures drawn by the engine
 * (edits/preview_edit and underwater/get_depth_map answer with image bytes, not JSON), the
 * proposed list of instructions a preview draws, and plain words for what went wrong.
 */
import { ApiCallError } from "../api/client";
import { API_BASE, type ApiParams, type Edit, type EditKind, type NewEdit, type Touchups } from "../api/types";

export interface Picture {
  url: string;
}

type PictureFn = "edits/preview_edit" | "underwater/get_depth_map";

/** Ask the engine to draw a picture; the answer is image bytes, shown through an object URL. */
export async function fetchPicture<K extends PictureFn>(fn: K, params: ApiParams<K>, signal?: AbortSignal): Promise<Picture> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE}/${fn}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(params),
      credentials: "same-origin",
      signal,
    });
  } catch (e) {
    if (e instanceof DOMException && e.name === "AbortError") throw e;
    throw new ApiCallError(fn, 0, "NETWORK", e instanceof Error ? e.message : String(e));
  }
  if (!response.ok) {
    let body: { code?: string; message?: string; details?: Record<string, unknown> } = {};
    try {
      body = JSON.parse(await response.text());
    } catch {
      /* not JSON */
    }
    throw new ApiCallError(fn, response.status, (body.code ?? "BAD_RESPONSE") as ApiCallError["code"], body.message ?? `the engine answered ${response.status}`, body.details ?? {});
  }
  const blob = await response.blob();
  const url = typeof URL.createObjectURL === "function" ? URL.createObjectURL(blob) : `data:${blob.type},`;
  return { url };
}

export function dropPicture(p: Picture | null): void {
  if (p && p.url.startsWith("blob:") && typeof URL.revokeObjectURL === "function") URL.revokeObjectURL(p.url);
}

/** The photo's instructions with the ones being changed swapped in (added at the end when new). */
export function proposed(edits: Edit[], changes: Partial<Record<EditKind, Record<string, unknown>>>, without: EditKind[] = []): NewEdit[] {
  const out: NewEdit[] = [];
  const done = new Set<EditKind>();
  for (const e of edits) {
    if (without.includes(e.kind)) continue;
    const c = changes[e.kind];
    if (c && !done.has(e.kind)) {
      out.push({ kind: e.kind, params: { ...e.params, ...c } });
      done.add(e.kind);
    } else out.push({ kind: e.kind, params: e.params });
  }
  for (const [kind, params] of Object.entries(changes) as [EditKind, Record<string, unknown>][]) {
    if (!done.has(kind) && !without.includes(kind) && !isNeutral(kind, params)) out.push({ kind, params });
  }
  return out;
}

/** A slider at its middle adds nothing. */
export function isNeutral(kind: EditKind, params: Record<string, unknown>): boolean {
  if (kind === "brightness" || kind === "contrast" || kind === "saturation") return Number(params.amount ?? 0) === 0;
  if (kind === "straighten") return Number(params.angle ?? 0) === 0;
  return false;
}

export const STANDARD_TOUCHUPS: Touchups = {
  water_type: "blue_ocean",
  depth: 50,
  strength: 100,
  warmth: 0,
  tint: 0,
  brightness: 0,
  contrast: 0,
  saturation: 0,
};

/** Plain words for a failed call in the edit screens. */
export function editWords(e: unknown): string {
  if (e instanceof ApiCallError) {
    if (e.code === "NOT_AVAILABLE") return "The underwater fix is switched off. Turn it on in Settings, on the Features page.";
    if (e.code === "EXTERNAL_FAILED") return "The photo's file could not be read. Is its disk connected?";
    return e.plain;
  }
  return e instanceof Error ? e.message : String(e);
}

/** "+12", "−3°", "0". */
export function signed(n: number, unit = ""): string {
  if (n === 0) return `0${unit}`;
  return `${n > 0 ? "+" : "−"}${Math.abs(n)}${unit}`;
}
