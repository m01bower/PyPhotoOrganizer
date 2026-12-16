/**
 * Everything Photo Review needs from L4 in one hook, so its own code holds one small block:
 * - compare(photoId): the C key and Actions › Compare side by side open the photo's stack;
 * - openList(): Actions › Similar photos (the stacks and the look-alike search);
 * - element: the windows, rendered once at the end of Photo Review.
 * The stack badge, the Issues box and the menu all reach compare through openStack's event.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { call } from "../api/client";
import { useNotices } from "../state/notices";
import { CompareWindow } from "./CompareWindow";
import { SimilarWindow } from "./SimilarWindow";
import { OPEN_STACK_EVENT, loadStacks } from "./stacks";

interface Options {
  focusId: number | null;
  /** Reload the grid and the changed photos after a stack is decided. */
  onChanged: () => void;
  onOpenLarge: (ids: number[], start: number) => void;
}

export function useSimilar({ focusId, onChanged, onOpenLarge }: Options) {
  const { notify, fail } = useNotices();
  const [list, setList] = useState<null | "stacks" | "lookalikes">(null);
  const [compareId, setCompareId] = useState<number | null>(null);
  const [token, setToken] = useState(0);
  const fromList = useRef(false);
  const focus = useRef(focusId);
  focus.current = focusId;

  useEffect(() => {
    loadStacks().catch(() => undefined);
  }, []);

  const compare = useCallback(
    async (photoId: number | null) => {
      if (photoId === null) {
        notify("Select a photo in a stack first; its stack opens side by side.");
        return;
      }
      try {
        const page = await call("similar/list_similar_groups", { photo_id: photoId, status: "open", page_size: 1 });
        const group = page.items[0];
        if (group) {
          fromList.current = false;
          setCompareId(group.group_id);
        } else {
          notify("This photo is not in a stack to look at. Actions › Similar photos › Look-alikes finds photos that look like it.", "info", {
            label: "Look-alikes",
            run: () => setList("lookalikes"),
          });
        }
      } catch (e) {
        fail(e, "Opening the stack");
      }
    },
    [notify, fail],
  );

  useEffect(() => {
    const onOpen = (e: Event) => void compare((e as CustomEvent<number>).detail);
    window.addEventListener(OPEN_STACK_EVENT, onOpen);
    return () => window.removeEventListener(OPEN_STACK_EVENT, onOpen);
  }, [compare]);

  const finished = useCallback(
    async (next: boolean) => {
      loadStacks().catch(() => undefined);
      onChanged();
      setToken((t) => t + 1);
      if (!next) return;
      if (fromList.current) {
        try {
          const page = await call("similar/list_similar_groups", { status: "open", page_size: 1 });
          setCompareId(page.items[0]?.group_id ?? null);
          if (!page.items[0]) notify("That was the last stack to look at.", "done");
        } catch {
          setCompareId(null);
        }
      } else setCompareId(null);
    },
    [onChanged, notify],
  );

  const element = (
    <>
      {list && (
        <SimilarWindow
          photoId={focusId}
          start={list}
          refreshToken={token}
          onClose={() => setList(null)}
          onOpenLarge={onOpenLarge}
          onCompare={(id) => {
            fromList.current = true;
            setCompareId(id);
          }}
        />
      )}
      {compareId !== null && (
        <CompareWindow key={compareId} targetId={compareId} onClose={() => setCompareId(null)} onFinished={(n) => void finished(n)} onOpenLarge={onOpenLarge} />
      )}
    </>
  );

  const compareFocused = useCallback(() => void compare(focus.current), [compare]);
  const openList = useCallback(() => setList("stacks"), []);
  return { compare: compareFocused, openList, element };
}
