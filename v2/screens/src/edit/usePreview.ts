/**
 * The live picture: the engine draws the photo with a proposed list of instructions. While a
 * slider moves, one drawing is asked for at a time, at most every 150 ms, and only the newest
 * list counts (Spec 7: no refresh button; the picture updates as a slider moves).
 */
import { useEffect, useRef, useState } from "react";
import type { NewEdit } from "../api/types";
import { dropPicture, editWords, fetchPicture, type Picture } from "./engine";

const EVERY_MS = 150;

export interface PreviewState {
  picture: Picture | null;
  drawing: boolean;
  error: string | null;
}

/** `edits` null: nothing to draw yet (the list is loading). */
export function usePreview(photoId: number | null, edits: NewEdit[] | null): PreviewState {
  const [state, setState] = useState<PreviewState>({ picture: null, drawing: false, error: null });
  const want = useRef<string | null>(null);
  const busy = useRef(false);
  const last = useRef(0);
  const shown = useRef<Picture | null>(null);
  const alive = useRef(true);

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      dropPicture(shown.current);
      shown.current = null;
    };
  }, []);

  const key = photoId === null || edits === null ? null : JSON.stringify([photoId, edits]);

  useEffect(() => {
    want.current = key;
    if (key === null) return;
    const pump = async () => {
      if (busy.current || want.current === null) return;
      const wait = last.current + EVERY_MS - Date.now();
      if (wait > 0) {
        busy.current = true;
        await new Promise((r) => setTimeout(r, wait));
        busy.current = false;
      }
      const asked = want.current;
      if (asked === null || !alive.current) return;
      const [pid, list] = JSON.parse(asked) as [number, NewEdit[]];
      busy.current = true;
      last.current = Date.now();
      setState((s) => ({ ...s, drawing: true }));
      try {
        const pic = await fetchPicture("edits/preview_edit", { photo_id: pid, edits: list, size: "screen" });
        if (!alive.current) {
          dropPicture(pic);
          return;
        }
        dropPicture(shown.current);
        shown.current = pic;
        setState({ picture: pic, drawing: false, error: null });
      } catch (e) {
        if (alive.current) setState((s) => ({ ...s, drawing: false, error: editWords(e) }));
      } finally {
        busy.current = false;
      }
      if (alive.current && want.current !== asked) void pump();
    };
    void pump();
  }, [key]);

  return state;
}
