/**
 * Photo Review's hook into the Settings window: the Settings menu opens it at each page; Ctrl+, opens it at
 * Appearance; other windows open it at a page, such as the Import window's "Open Settings ›
 * Archive and disks". At start it also puts this device's accent colour and text size on the page,
 * remembers marks on photos, and makes the keys changed in Settings › Keys work (CC-013).
 */
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { call } from "../api/client";
import type { ThemeChoice } from "../theme/useTheme";
import { applyAppearance, saveShowMarks } from "./appearance";
import { aliases, passOn } from "./keyBindings";
import { KEYS_CHANGED } from "./KeysPage";
import { useHolidaysOn } from "./holidaysFeature";
import { SettingsWindow, visiblePages, type SettingsPage } from "./SettingsWindow";

export function useSettingsScreens(
  theme: { choice: ThemeChoice; setChoice: (c: ThemeChoice) => void },
  marks?: { on: boolean; set: (on: boolean) => void },
  /** People… at the foot of the pages (who the archive keeps photos for). */
  onPeople?: () => void,
): {
  open: (page?: SettingsPage) => void;
  element: ReactNode;
  /** The Settings menu's pages: Holidays only while the Holidays feature is on. */
  pages: { key: SettingsPage; label: string }[];
} {
  const [page, setPage] = useState<SettingsPage | null>(null);
  const open = useCallback((p: SettingsPage = "appearance") => setPage(p), []);
  const holidaysOn = useHolidaysOn();

  useEffect(() => applyAppearance(), []);
  const marksOn = marks?.on;
  useEffect(() => {
    if (marksOn !== undefined) saveShowMarks(marksOn);
  }, [marksOn]);

  // The changed keys: read at start and after Settings › Keys changes one.
  const pairs = useRef<ReturnType<typeof aliases>>([]);
  useEffect(() => {
    const load = () =>
      call("settings/get_key_bindings", {})
        .then((b) => (pairs.current = aliases(b)))
        .catch(() => undefined); // an engine without changed keys keeps the standard ones
    void load();
    const onKey = (e: KeyboardEvent) => void passOn(e, pairs.current);
    window.addEventListener("keydown", onKey, true);
    window.addEventListener(KEYS_CHANGED, load);
    return () => {
      window.removeEventListener("keydown", onKey, true);
      window.removeEventListener(KEYS_CHANGED, load);
    };
  }, []);

  const element = page ? <SettingsWindow page={page} onPage={setPage} theme={theme} marks={marks} onPeople={onPeople && (() => { setPage(null); onPeople(); })} onClose={() => setPage(null)} /> : null;
  return { open, element, pages: visiblePages(holidaysOn) };
}
