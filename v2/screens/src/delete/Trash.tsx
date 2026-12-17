/**
 * Trash: one window with two ways in (D-46; Spec 7, Delete marked photos; boards DeleteMarked and
 * DeleteVault). "We really should not be 2 ways. Just one screen two ways to get to it is fine."
 *
 * Section 1, "Marked to delete" (MarkedSection): the photos with the red X, not deleted yet.
 * Section 2, "In the delete vault" (VaultSection): what Delete moved, to restore or erase.
 * The Delete key, the selection bar, right-click and Ctrl+Delete open it at section 1; the sidebar's
 * Review › Trash › Delete vault opens it at section 2. Both sections are always there.
 *
 * After any action both sections load again from the engine (one shared token), so the window
 * shows exactly what closing and opening it again would show. After Delete the window stays open
 * and section 2 comes into view, where the photos now are.
 */
import { useCallback, useRef, useState } from "react";
import { Modal } from "../components/Dialogs";
import { MarkedSection } from "./MarkedSection";
import { VaultSection } from "./VaultSection";

export type TrashStart = "marked" | "vault";

export const TRASH_LINE =
  "Delete moves photos to the delete vault. You can bring them back from there until you erase them. Erasing removes the file for good but keeps a record.";

export function Trash({ start, offerIds, onClose, onChanged }: {
  /** Which section to show first. */
  start: TrashStart;
  /** Selected photos to offer when nothing has the red X (the Delete key); empty otherwise. */
  offerIds: number[];
  onClose: () => void;
  /** Photos were marked, moved, brought back, erased or forgotten: the grid reloads. */
  onChanged: () => void;
}) {
  const [token, setToken] = useState(0);
  const vault = useRef<HTMLDivElement>(null);
  /** Bring "In the delete vault" into view once its list has loaded (it is short until then). */
  const wantVault = useRef(start === "vault");
  const changed = useCallback(() => {
    setToken((t) => t + 1);
    onChanged();
  }, [onChanged]);
  const showVault = useCallback(() => {
    wantVault.current = true;
  }, []);
  const vaultLoaded = useCallback(() => {
    if (!wantVault.current) return;
    wantVault.current = false;
    requestAnimationFrame(() => vault.current?.scrollIntoView?.({ block: "start" }));
  }, []);

  return (
    <Modal title="Trash" onClose={onClose} className="dl-window" back>
      <p className="dl-explain">{TRASH_LINE}</p>
      <MarkedSection offerIds={offerIds} token={token} onChanged={changed} onMoved={showVault} />
      <div ref={vault} className="dl-anchor">
        <VaultSection token={token} onChanged={changed} onLoaded={vaultLoaded} />
      </div>
    </Modal>
  );
}
