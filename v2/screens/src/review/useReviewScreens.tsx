/**
 * Everything Photo Review needs from Needs review and Duplicates in one hook, so its own code holds
 * one small block:
 * - openNeedsReview(): the sidebar's Review › Needs review;
 * - openDuplicates(): the sidebar's Review › Duplicates; openRules(): its Rules button;
 * - pickFromSidebar(pick): while Needs review is open, the sidebar's Needs review lists choose what
 *   it shows (true: handled); any other sidebar pick goes back to the photos (false: Photo Review
 *   shows it as usual);
 * - activeKey: the sidebar node to show as chosen while Needs review is open (null otherwise);
 * - element: the views and the compare view they open, rendered once at the end of Photo Review.
 * Needs review and Duplicates open in Photo Review's layout, beside the sidebar (ReviewPane).
 * Compare is the existing compare view (src/similar), opened on a duplicate group, on a photo and
 * its notes file, or from the Issues box (openCopies); Underwater check opens the Underwater fix
 * screen (src/edit) on the photos waiting for a check.
 */
import { useCallback, useEffect, useState } from "react";
import { call } from "../api/client";
import type { MergeKind, ReviewQueue, TreeNode } from "../api/types";
import { pickKey, type Pick } from "../components/Sidebar";
import { UnderwaterView } from "../edit/UnderwaterView";
import "../edit/edit.css";
import { CompareWindow } from "../similar/CompareWindow";
import { OPEN_COPIES_EVENT } from "./copies";
import { DuplicatesWindow, allGroups } from "./DuplicatesWindow";
import { NeedsReviewWindow, type OtherList } from "./NeedsReviewWindow";
import { useNotices } from "../state/notices";
import { listForLabel, type ReviewList } from "./words";

interface Options {
  /** Dates or photos changed: reload the grid. */
  onChanged: () => void;
  onOpenLarge: (ids: number[], start: number) => void;
  /** Actions › Similar photos. */
  onOpenSimilar: () => void;
  /** Actions › Location review. */
  onLocationReview: () => void;
  /** The sidebar is shown: it chooses the list; without it Needs review shows a list picker. */
  sidebarShown?: boolean;
  /** Changes when dates changed elsewhere (the details panel, a background job): counts and lists again. */
  refreshToken?: number;
}

type Window = null | { kind: "review"; queue: ReviewQueue | null } | { kind: "sidecars" } | { kind: "duplicates"; rules: boolean } | { kind: "underwater"; ids: number[] };

export function useReviewScreens({ onChanged, onOpenLarge, onOpenSimilar, onLocationReview, sidebarShown = true, refreshToken = 0 }: Options) {
  const { notify, fail } = useNotices();
  const [win, setWin] = useState<Window>(null);
  const [compare, setCompare] = useState<{ kind: MergeKind; id: number } | null>(null);
  const [token, setToken] = useState(0);

  const [lists, setLists] = useState<TreeNode[]>([]);
  const close = useCallback(() => setWin(null), []);
  const open = win !== null && win.kind !== "underwater";

  // The sidebar's Needs review lists, to show the one open as chosen.
  useEffect(() => {
    if (!open) return;
    let live = true;
    call("filters/list_tree_nodes", { tree: "needs_review", page_size: 100 })
      .then((p) => live && setLists(p.items))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [open, token, refreshToken]);

  // The Issues box's Compare side by side on a photo that looks like a duplicate.
  useEffect(() => {
    const onOpen = (e: Event) => {
      const photoId = (e as CustomEvent<number>).detail;
      allGroups()
        .then((groups) => {
          const g = groups.find((x) => x.photos.some((p) => p.photo_id === photoId));
          if (g) setCompare({ kind: "duplicate_group", id: g.group_id });
          else notify("This photo is no longer in a group of copies; it may have been settled already.", "info");
        })
        .catch((err) => fail(err, "Finding the photo's copies"));
    };
    window.addEventListener(OPEN_COPIES_EVENT, onOpen);
    return () => window.removeEventListener(OPEN_COPIES_EVENT, onOpen);
  }, [notify, fail]);
  /** Underwater check: the Underwater fix screen (src/edit) on every photo waiting for a check. */
  const openUnderwaterCheck = useCallback(
    async (node: TreeNode | null) => {
      try {
        const ids = node ? (await call("filters/list_photos", { filter: await call("filters/get_node_filter", { node_ref: node.node_ref }), page_size: 500 })).items.map((p) => p.photo_id) : [];
        if (!ids.length) notify("No underwater photos are waiting for a check.", "info");
        else setWin({ kind: "underwater", ids });
      } catch (e) {
        fail(e, "Listing the underwater photos to check");
      }
    },
    [notify, fail],
  );

  const onOther = useCallback(
    (list: OtherList, node: TreeNode | null) => {
      if (list === "Duplicates") setWin({ kind: "duplicates", rules: false });
      else if (list === "Notes files disagree") setWin({ kind: "sidecars" });
      else if (list === "Similar photos") {
        setWin(null);
        onOpenSimilar();
      } else if (list === "Places disagree") {
        setWin(null);
        onLocationReview();
      } else void openUnderwaterCheck(node);
    },
    [onOpenSimilar, onLocationReview, openUnderwaterCheck],
  );

  const element = (
    <>
      {(win?.kind === "review" || win?.kind === "sidecars") && (
        <NeedsReviewWindow
          queue={win.kind === "review" ? win.queue : null}
          sidecars={win.kind === "sidecars"}
          onQueue={(queue) => setWin({ kind: "review", queue })}
          showLists={!sidebarShown}
          onClose={close}
          onOther={onOther}
          onCompareSidecar={(id) => setCompare({ kind: "sidecar_conflict", id })}
          onOpenLarge={onOpenLarge}
          onChanged={onChanged}
          refreshToken={token + refreshToken}
        />
      )}
      {win?.kind === "duplicates" && (
        <DuplicatesWindow
          key={String(win.rules)}
          startWithRules={win.rules}
          onClose={close}
          onCompare={(id) => setCompare({ kind: "duplicate_group", id })}
          onOpenLarge={onOpenLarge}
          onChanged={onChanged}
          refreshToken={token}
        />
      )}
      {win?.kind === "underwater" && (
        <UnderwaterView
          ids={win.ids}
          startId={win.ids[0]}
          onClose={(changed) => {
            if (changed.length) onChanged();
            setWin({ kind: "review", queue: null });
          }}
          onEditTools={(_id, changed) => {
            if (changed.length) onChanged();
            notify("Select the photo in the grid and press E for the edit tools.", "info");
          }}
        />
      )}
      {compare && (
        <CompareWindow
          key={`${compare.kind}:${compare.id}`}
          kind={compare.kind}
          targetId={compare.id}
          subtitle={compare.kind === "duplicate_group" ? "Same picture, saved in different places" : "The photo and its notes file"}
          onClose={() => setCompare(null)}
          onFinished={(next) => {
            onChanged();
            setToken((t) => t + 1);
            if (next) setCompare(null);
          }}
          onOpenLarge={onOpenLarge}
        />
      )}
    </>
  );

  /** Which list a sidebar pick is, while Needs review is open. */
  const pickFromSidebar = useCallback(
    (p: Pick): boolean => {
      if (!open) return false;
      // the engine's own name for the node when known: the sidebar shows other words ("4 Problems")
      const engineName = p.kind === "node" ? lists.find((n) => n.node_ref === p.ref)?.label ?? p.label : "";
      const list: ReviewList | null = p.kind === "node" && p.ref.startsWith("filter:") ? listForLabel(engineName) : null;
      if (!list) {
        setWin(null);
        return false;
      }
      if (list.kind === "queue") setWin({ kind: "review", queue: list.queue });
      else if (list.kind === "duplicates") setWin({ kind: "duplicates", rules: false });
      else if (list.kind === "sidecars") setWin({ kind: "sidecars" });
      else onOther(list.label as OtherList, lists.find((n) => n.node_ref === (p.kind === "node" ? p.ref : "")) ?? null);
      return true;
    },
    [open, onOther, lists],
  );

  // The sidebar node of the list shown.
  const shownList: ReviewList | null =
    win?.kind === "review" && win.queue ? { kind: "queue", queue: win.queue } : win?.kind === "duplicates" ? { kind: "duplicates" } : win?.kind === "sidecars" ? { kind: "sidecars" } : null;
  const node = shownList ? lists.find((n) => JSON.stringify(listForLabel(n.label)) === JSON.stringify(shownList)) : undefined;
  const activeKey = node ? pickKey({ kind: "node", ref: node.node_ref, label: node.label }) : null;

  return {
    pickFromSidebar,
    activeKey: open ? activeKey : null,
    openNeedsReview: useCallback(() => setWin({ kind: "review", queue: null }), []),
    openDuplicates: useCallback(() => setWin({ kind: "duplicates", rules: false }), []),
    openRules: useCallback(() => setWin({ kind: "duplicates", rules: true }), []),
    /** Close Needs review or Duplicates (the top bar's Photos tab). */
    close,
    element,
  };
}
