/**
 * Photo Review's hook into the export screens: two File menu items (Export…, Checked-out photos)
 * and the window that is open. Export acts on the selected photos (or the photo right-clicked).
 */
import { useState, type ReactNode } from "react";
import type { MenuItem } from "../components/MenuBar";
import { CheckOutsWindow } from "./CheckOutsWindow";
import { ExportDialog } from "./ExportDialog";

export function useExportScreens(selectedIds: number[]): { menuItems: MenuItem[]; element: ReactNode; open: boolean } {
  const [open, setOpen] = useState<{ kind: "export"; ids: number[] } | { kind: "checkouts" } | null>(null);
  const menuItems: MenuItem[] = [
    { label: "Export…", run: () => setOpen({ kind: "export", ids: selectedIds }) },
    { label: "Checked-out photos", run: () => setOpen({ kind: "checkouts" }) },
  ];
  const element =
    open?.kind === "export" ? (
      <ExportDialog photoIds={open.ids} onClose={() => setOpen(null)} onShowCheckOuts={() => setOpen({ kind: "checkouts" })} />
    ) : open?.kind === "checkouts" ? (
      <CheckOutsWindow onClose={() => setOpen(null)} />
    ) : null;
  return { menuItems, element, open: open !== null };
}
