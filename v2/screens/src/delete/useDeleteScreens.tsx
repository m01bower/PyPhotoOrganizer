/**
 * Photo Review's hook into Trash (D-46; Spec 7, Delete marked photos): one window, two ways in.
 * The plain Delete key, the selection bar, right-click and Ctrl+Delete open it at "Marked to delete"
 * (the red-X photos, or an offer to mark the selection); the sidebar's Review › Trash › Delete vault
 * opens it at "In the delete vault". Nothing is deleted without the window.
 */
import { useCallback, useEffect, useState, type ReactNode } from "react";
import { Trash, type TrashStart } from "./Trash";
import "./delete.css";

type Shown = null | { start: TrashStart; offer: number[] };

export function useDeleteScreens({ onChanged }: { onChanged: () => void }): {
  /** Trash at "Marked to delete"; `offerIds` are the selected photos to offer when nothing has the red X (the Delete key). */
  openDeleteMarked: (offerIds?: number[]) => void;
  /** Trash at "In the delete vault". */
  openVault: () => void;
  element: ReactNode;
} {
  const [shown, setShown] = useState<Shown>(null);
  const openDeleteMarked = useCallback((offerIds: number[] = []) => setShown({ start: "marked", offer: offerIds }), []);
  const openVault = useCallback(() => setShown({ start: "vault", offer: [] }), []);
  const close = useCallback(() => setShown(null), []);

  // While the window is open its keys stay in it, so Photo Review's keys (D, F, Delete…) do not reach the grid.
  useEffect(() => {
    if (!shown) return;
    const stop = (e: KeyboardEvent) => e.stopPropagation();
    document.addEventListener("keydown", stop);
    return () => document.removeEventListener("keydown", stop);
  }, [shown]);

  const element = shown ? <Trash key={`${shown.start}:${shown.offer.join(",")}`} start={shown.start} offerIds={shown.offer} onClose={close} onChanged={onChanged} /> : null;

  return { openDeleteMarked, openVault, element };
}
