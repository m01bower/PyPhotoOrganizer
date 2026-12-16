/** Photo Review's hook into the migration window: one File menu item and the window when it is open. */
import { useState, type ReactNode } from "react";
import type { MenuItem } from "../components/MenuBar";
import { MigrationWindow } from "./MigrationWindow";

export function useMigrationScreen(): { menuItems: MenuItem[]; element: ReactNode } {
  const [open, setOpen] = useState(false);
  return {
    menuItems: [{ label: "Migrate from PyPhotoOrganizer 2.x…", run: () => setOpen(true) }],
    element: open ? <MigrationWindow onClose={() => setOpen(false)} /> : null,
  };
}
