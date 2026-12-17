/**
 * The picture the engine draws with a proposed list of instructions (Spec 7: no refresh button).
 *
 * - While a slider moves (delay > 0) nothing is asked for until it has rested for `delay` ms, so a
 *   drag sends one request, not one per step; the screen shows the move on the picture it already
 *   has meanwhile (EditView's live look).
 * - A newer request cancels the older one, and an answer that comes back after a newer one was
 *   asked for is thrown away.
 * - The picture on screen stays until the next one is fully decoded: the stage is never blank.
 * - `revision` names what the instructions alone do not say, such as the photo's quarter turns:
 *   a turn changes the picture while the list stays the same.
 */
import { useEffect, useRef, useState } from "react";
import type { ImageSize, NewEdit } from "../api/types";
import { dropPicture, editWords, fetchPicture, type Picture } from "./engine";

/** How long a slider must rest before the engine is asked to draw it. */
export const REST_MS = 250;

/** A drawn picture and the instructions it was drawn with. */
export interface DrawnPicture extends Picture {
  edits: NewEdit[];
}

export interface PreviewState {
  picture: DrawnPicture | null;
  drawing: boolean;
  error: string | null;
}

export interface PreviewOptions {
  revision?: number;
  size?: ImageSize;
  /** ms to wait for the list to rest (a slider moving); 0 asks at once. */
  delay?: number;
}

/** Resolves once the picture is decoded and can be shown at once (never rejects). */
function decoded(url: string): Promise<void> {
  if (typeof Image === "undefined") return Promise.resolve();
  const img = new Image();
  img.src = url;
  return typeof img.decode === "function" ? img.decode().catch(() => undefined) : Promise.resolve();
}

/** `edits` null: nothing to draw yet (the list is loading). */
export function usePreview(photoId: number | null, edits: NewEdit[] | null, { revision = 0, size = "screen", delay = 0 }: PreviewOptions = {}): PreviewState {
  const [state, setState] = useState<PreviewState>({ picture: null, drawing: false, error: null });
  const asked = useRef(0);
  const cancel = useRef<AbortController | null>(null);
  const shown = useRef<DrawnPicture | null>(null);
  const retired = useRef<DrawnPicture | null>(null);
  const alive = useRef(true);

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      cancel.current?.abort();
      dropPicture(shown.current);
      dropPicture(retired.current);
      shown.current = retired.current = null;
    };
  }, []);

  const key = photoId === null || edits === null ? null : JSON.stringify([photoId, edits, revision, size]);

  useEffect(() => {
    if (key === null) return;
    const mine = ++asked.current;
    const [pid, list] = JSON.parse(key) as [number, NewEdit[]];
    const timer = setTimeout(async () => {
      cancel.current?.abort();
      const ctl = new AbortController();
      cancel.current = ctl;
      setState((s) => ({ ...s, drawing: true }));
      try {
        const pic = await fetchPicture("edits/preview_edit", { photo_id: pid, edits: list, size }, ctl.signal);
        await decoded(pic.url);
        if (!alive.current || mine !== asked.current) {
          dropPicture(pic);
          return;
        }
        // the picture before last is surely off screen now; the last one may still be painted
        dropPicture(retired.current);
        retired.current = shown.current;
        shown.current = { ...pic, edits: list };
        setState({ picture: shown.current, drawing: false, error: null });
      } catch (e) {
        if (e instanceof DOMException && e.name === "AbortError") return;
        if (alive.current && mine === asked.current) setState((s) => ({ ...s, drawing: false, error: editWords(e) }));
      }
    }, delay);
    return () => clearTimeout(timer);
    // size is in the key; delay only says when to ask
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  return state;
}
