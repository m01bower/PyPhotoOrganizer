/** Photo Review's hook into the migration window: open() (from the Import screen) and the window when it is open. */
import { useCallback, useState, type ReactNode } from "react";
import { MigrationWindow } from "./MigrationWindow";

export function useMigrationScreen(): { open: () => void; element: ReactNode } {
  const [shown, setShown] = useState(false);
  return {
    open: useCallback(() => setShown(true), []),
    element: shown ? <MigrationWindow onClose={() => setShown(false)} /> : null,
  };
}
