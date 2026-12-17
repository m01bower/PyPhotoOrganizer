/**
 * Photo Review's hook into the delete screens (Spec 7, Delete marked photos): Delete marked
 * photos… (Ctrl+Delete), the plain Delete key (the red-X photos, or an offer to mark the selection),
 * and the delete vault (the sidebar's Review › Trash › Delete vault). Nothing is deleted without the window.
 */
import { useCallback, useEffect, useState, type ReactNode } from "react";
import { DeleteMarked } from "./DeleteMarked";
import { DeleteVault } from "./DeleteVault";
import "./delete.css";

type Shown = null | { kind: "marked"; offer: number[] } | { kind: "vault" };

export function useDeleteScreens({ onChanged }: { onChanged: () => void }): {
  /** Delete marked photos; `offerIds` are the selected photos to offer when nothing has the red X (the Delete key). */
  openDeleteMarked: (offerIds?: number[]) => void;
  openVault: () => void;
  element: ReactNode;
} {
  const [shown, setShown] = useState<Shown>(null);
  const openDeleteMarked = useCallback((offerIds: number[] = []) => setShown({ kind: "marked", offer: offerIds }), []);
  const openVault = useCallback(() => setShown({ kind: "vault" }), []);
  const close = useCallback(() => setShown(null), []);

  // While a window is open its keys stay in it, so Photo Review's keys (D, F, Delete…) do not reach the grid.
  useEffect(() => {
    if (!shown) return;
    const stop = (e: KeyboardEvent) => e.stopPropagation();
    document.addEventListener("keydown", stop);
    return () => document.removeEventListener("keydown", stop);
  }, [shown]);

  const element =
    shown?.kind === "marked" ? (
      <DeleteMarked offerIds={shown.offer} onClose={close} onDone={onChanged} />
    ) : shown?.kind === "vault" ? (
      <DeleteVault onClose={close} onChanged={onChanged} />
    ) : null;

  return { openDeleteMarked, openVault, element };
}
