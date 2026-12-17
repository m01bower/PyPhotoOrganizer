/**
 * Photo Review's hook into the export screens: exportPhotos() (right-click on a photo › Export…)
 * and openCheckOuts() (the Import screen's Checked-out photos), and the window that is open.
 * Export acts on the selected photos (or the photo right-clicked).
 */
import { useState, type ReactNode } from "react";
import { CheckOutsWindow } from "./CheckOutsWindow";
import { ExportDialog } from "./ExportDialog";
import { useNotices } from "../state/notices";

export function useExportScreens(selectedIds: number[]): { exportPhotos: () => void; openCheckOuts: () => void; element: ReactNode; open: boolean } {
  const { notify } = useNotices();
  const [open, setOpen] = useState<{ kind: "export"; ids: number[] } | { kind: "checkouts" } | null>(null);
  const exportPhotos = () => {
    if (!selectedIds.length) {
      notify("Choose photos first: click one in the grid, or Ctrl+A for all. Then right-click one and choose Export…");
      return;
    }
    setOpen({ kind: "export", ids: selectedIds });
  };
  const openCheckOuts = () => setOpen({ kind: "checkouts" });
  const element =
    open?.kind === "export" ? (
      <ExportDialog photoIds={open.ids} onClose={() => setOpen(null)} onShowCheckOuts={() => setOpen({ kind: "checkouts" })} />
    ) : open?.kind === "checkouts" ? (
      <CheckOutsWindow onClose={() => setOpen(null)} />
    ) : null;
  return { exportPhotos, openCheckOuts, element, open: open !== null };
}
