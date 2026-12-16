/**
 * Everything Photo Review needs from Needs review and Duplicates in one hook, so its own code holds
 * one small block:
 * - openNeedsReview(): Actions › Needs review;
 * - openDuplicates(): Actions › Duplicates; openRules(): Actions › Duplicate rules…;
 * - element: the windows and the compare view they open, rendered once at the end of Photo Review.
 * Compare is the existing compare view (src/similar), opened on a duplicate group or on a photo and
 * its notes file.
 */
import { useCallback, useState } from "react";
import type { MergeKind } from "../api/types";
import { CompareWindow } from "../similar/CompareWindow";
import { DuplicatesWindow } from "./DuplicatesWindow";
import { NeedsReviewWindow, type OtherList } from "./NeedsReviewWindow";
import { useNotices } from "../state/notices";

interface Options {
  /** Dates or photos changed: reload the grid. */
  onChanged: () => void;
  onOpenLarge: (ids: number[], start: number) => void;
  /** Actions › Similar photos. */
  onOpenSimilar: () => void;
  /** Actions › Location review. */
  onLocationReview: () => void;
}

type Window = null | { kind: "review" } | { kind: "duplicates"; rules: boolean };

export function useReviewScreens({ onChanged, onOpenLarge, onOpenSimilar, onLocationReview }: Options) {
  const { notify } = useNotices();
  const [win, setWin] = useState<Window>(null);
  const [compare, setCompare] = useState<{ kind: MergeKind; id: number } | null>(null);
  const [token, setToken] = useState(0);

  const close = useCallback(() => setWin(null), []);
  const onOther = useCallback(
    (list: OtherList) => {
      if (list === "Duplicates") setWin({ kind: "duplicates", rules: false });
      else if (list === "Similar photos") {
        setWin(null);
        onOpenSimilar();
      } else if (list === "Places disagree") {
        setWin(null);
        onLocationReview();
      } else notify("Underwater photos to check open from Actions › Underwater fix (U).", "info");
    },
    [onOpenSimilar, onLocationReview, notify],
  );

  const element = (
    <>
      {win?.kind === "review" && (
        <NeedsReviewWindow
          onClose={close}
          onOther={onOther}
          onCompareSidecar={(id) => setCompare({ kind: "sidecar_conflict", id })}
          onOpenLarge={onOpenLarge}
          onChanged={onChanged}
          refreshToken={token}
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
      {compare && (
        <CompareWindow
          key={`${compare.kind}:${compare.id}`}
          kind={compare.kind}
          targetId={compare.id}
          subtitle={compare.kind === "duplicate_group" ? "Copies of the same picture" : "The photo and its notes file"}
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

  return {
    openNeedsReview: useCallback(() => setWin({ kind: "review" }), []),
    openDuplicates: useCallback(() => setWin({ kind: "duplicates", rules: false }), []),
    openRules: useCallback(() => setWin({ kind: "duplicates", rules: true }), []),
    element,
  };
}
