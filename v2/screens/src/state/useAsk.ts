/**
 * A one-time request from a key to the details panel: Enter asks for the Title (the cursor goes in it), D for
 * the date choice. The panel may still be loading the photo, so the request waits for it, but only:
 * - once: the panel says `taken` when it has done it, so a panel drawn again later (every other photo chosen
 *   draws its Title afresh) never does it a second time;
 * - for what it was asked about: `owner` (the selection, or the photo in the large view). Choosing anything
 *   else, or the same photo again with a click, ends the request, and the keyboard stays with the photos.
 * Before this, the request was a number that stayed set: after the first Enter, every photo clicked put the
 * cursor in its Title as soon as its details had loaded, and the next letter key was typed into the title.
 */
import { useCallback, useMemo, useRef, useState } from "react";

export interface Ask {
  /** Not 0 while the request waits to be done. */
  token: number;
  ask: () => void;
  taken: () => void;
}

export function useAsk(owner: unknown): Ask {
  const now = useRef(owner);
  now.current = owner;
  const last = useRef(0);
  const [asked, setAsked] = useState<{ token: number; owner: unknown } | null>(null);
  const token = asked && Object.is(asked.owner, owner) ? asked.token : 0;
  const ask = useCallback(() => setAsked({ token: ++last.current, owner: now.current }), []);
  const taken = useCallback(() => setAsked(null), []);
  return useMemo(() => ({ token, ask, taken }), [token, ask, taken]);
}
