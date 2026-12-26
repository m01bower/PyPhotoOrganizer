/**
 * Everything Photo Review needs from L4 in one hook, so its own code holds one small block:
 * - compare(): the C key and right-click › Compare side by side. Two or more
 *   photos selected: those photos, side by side, whether or not they are in a stack. One photo: its
 *   stack, open or already decided (CC-046: "Compare these 3 again");
 * - openList(): the sidebar's Review › Similar photos (the stacks and the look-alike search), shown in
 *   Photo Review's layout like Needs review; closeList() and listOpen for the sidebar;
 * - element: the windows, rendered once at the end of Photo Review.
 * The stack badge, the Issues box and the details panel reach a photo's stack through openStack's
 * event; only that stack-specific way says "This photo is not in a stack".
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { call } from "../api/client";
import type { SimilarGroup } from "../api/types";
import { useNotices } from "../state/notices";
import { CompareWindow } from "./CompareWindow";
import { SimilarWindow } from "./SimilarWindow";
import { OPEN_STACK_EVENT, loadStacks, reloadStacks } from "./stacks";

interface Options {
  focusId: number | null;
  /** The photos selected (two or more compare as a selection). */
  selectedIds?: number[];
  /** Bumped whenever the grid reloads (a Delete, a restore): the stack flags are asked for again. */
  gridVersion?: number;
  /** Reload the grid and the changed photos after a stack is decided. */
  onChanged: () => void;
  onOpenLarge: (ids: number[], start: number) => void;
}

type Target = { groupId: number; settled: boolean } | { photoIds: number[]; fromLookAlikes?: boolean };

/** The stack a photo belongs to that compare can open: open first, else one decided before; null if none. */
export async function stackOf(photoId: number): Promise<{ group: SimilarGroup | null; left: number }> {
  const page = await call("similar/list_similar_groups", { photo_id: photoId, page_size: 10 });
  const usable = page.items.filter((g) => g.count >= 2);
  const group = usable.find((g) => g.status === "open") ?? usable[0] ?? null;
  return { group, left: group?.count ?? page.items[0]?.count ?? 0 };
}

export function useSimilar({ focusId, selectedIds = [], gridVersion = 0, onChanged, onOpenLarge }: Options) {
  const { notify, fail } = useNotices();
  const [list, setList] = useState<null | "stacks" | "lookalikes">(null);
  const [target, setTarget] = useState<Target | null>(null);
  const [token, setToken] = useState(0);
  const fromList = useRef(false);
  const focus = useRef(focusId);
  focus.current = focusId;
  const selected = useRef(selectedIds);
  selected.current = selectedIds;

  // The stack flags follow the grid: a Delete or a restore elsewhere changes which photos are stacked.
  useEffect(() => {
    const t = setTimeout(() => loadStacks().catch(() => undefined), gridVersion ? 600 : 0);
    return () => clearTimeout(t);
  }, [gridVersion]);

  const compareSelection = useCallback(
    async (ids: number[]) => {
      try {
        // the selection is exactly a stack's photos: open the stack, so their details can be merged
        const { group } = await stackOf(ids[0]);
        if (group && group.count === ids.length) {
          const g = await call("similar/get_similar_group", { group_id: group.group_id });
          const live = new Set(g.members.filter((m) => m.photo.stage !== "in_vault").map((m) => m.photo.photo_id));
          if (ids.every((id) => live.has(id))) {
            fromList.current = false;
            setTarget({ groupId: group.group_id, settled: group.status !== "open" });
            return;
          }
        }
      } catch {
        // no stack to use: compare the selection as it is
      }
      fromList.current = false;
      setTarget({ photoIds: ids });
    },
    [],
  );

  /** The stack-specific way in (badge, Issues box, details panel): one photo's stack. */
  const compareStack = useCallback(
    async (photoId: number | null) => {
      if (photoId === null) {
        notify("Select a photo in a stack first; its stack opens side by side.");
        return;
      }
      try {
        const { group, left } = await stackOf(photoId);
        if (group) {
          fromList.current = false;
          setTarget({ groupId: group.group_id, settled: group.status !== "open" });
          return;
        }
        const many = selected.current.length >= 2 ? [...selected.current] : null;
        const words =
          left === 1
            ? "Only this photo of its stack is left, so there is nothing to compare it with."
            : "This photo is not in a stack to look at. Similar photos (on the left, under Review) has Look-alikes: it finds photos that look like it.";
        notify(
          words,
          "info",
          many
            ? { label: `Compare the ${many.length} selected photos`, run: () => void compareSelection(many) }
            : { label: "Look-alikes", run: () => setList("lookalikes") },
        );
      } catch (e) {
        fail(e, "Opening the stack");
      }
    },
    [notify, fail, compareSelection],
  );

  useEffect(() => {
    const onOpen = (e: Event) => void compareStack((e as CustomEvent<number>).detail);
    window.addEventListener(OPEN_STACK_EVENT, onOpen);
    return () => window.removeEventListener(OPEN_STACK_EVENT, onOpen);
  }, [compareStack]);

  const finished = useCallback(
    async (next: boolean) => {
      reloadStacks().catch(() => undefined);
      onChanged();
      setToken((t) => t + 1);
      if (!next) {
        setTarget(null);
        return;
      }
      if (fromList.current) {
        try {
          const page = await call("similar/list_similar_groups", { status: "open", page_size: 1 });
          const g = page.items[0];
          setTarget(g ? { groupId: g.group_id, settled: false } : null);
          if (!g) notify("That was the last stack to look at.", "done");
        } catch {
          setTarget(null);
        }
      } else setTarget(null);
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
            setTarget({ groupId: id, settled: false });
          }}
          onCompareIds={(ids) => {
            fromList.current = false;
            setTarget({ photoIds: ids, fromLookAlikes: true });
          }}
        />
      )}
      {target && "groupId" in target && (
        <CompareWindow
          key={`g${target.groupId}`}
          targetId={target.groupId}
          settled={target.settled}
          onClose={() => setTarget(null)}
          onFinished={(n) => void finished(n)}
          onOpenLarge={onOpenLarge}
        />
      )}
      {target && "photoIds" in target && (
        <CompareWindow
          key={`p${target.photoIds.join(",")}`}
          targetId={0}
          photoIds={target.photoIds}
          askStack={target.fromLookAlikes}
          onClose={() => setTarget(null)}
          onFinished={(n) => void finished(n)}
          onOpenLarge={onOpenLarge}
        />
      )}
    </>
  );

  const compare = useCallback(() => {
    const ids = selected.current;
    if (ids.length >= 2) void compareSelection([...ids]);
    else void compareStack(ids[0] ?? focus.current);
  }, [compareSelection, compareStack]);
  const openList = useCallback(() => setList("stacks"), []);
  const closeList = useCallback(() => setList(null), []);
  /** listOpen: Similar photos shows in Photo Review's layout now (the sidebar marks its line). */
  return { compare, openList, closeList, listOpen: list !== null, element };
}
