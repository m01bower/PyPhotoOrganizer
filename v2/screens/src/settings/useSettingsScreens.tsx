/**
 * Photo Review's hook into the Settings window: the Settings menu opens it at each page; Ctrl+, opens it at
 * Appearance; other windows open it at a page, such as the Import window's "Open Settings ›
 * Archive and disks".
 */
import { useCallback, useState, type ReactNode } from "react";
import type { ThemeChoice } from "../theme/useTheme";
import { SettingsWindow, type SettingsPage } from "./SettingsWindow";

export function useSettingsScreens(theme: { choice: ThemeChoice; setChoice: (c: ThemeChoice) => void }): {
  open: (page?: SettingsPage) => void;
  element: ReactNode;
} {
  const [page, setPage] = useState<SettingsPage | null>(null);
  const open = useCallback((p: SettingsPage = "appearance") => setPage(p), []);
  const element = page ? <SettingsWindow page={page} onPage={setPage} theme={theme} onClose={() => setPage(null)} /> : null;
  return { open, element };
}
