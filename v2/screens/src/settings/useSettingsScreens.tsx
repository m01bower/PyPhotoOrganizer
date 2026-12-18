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
import { aliases, capture, passOn } from "./keyBindings";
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

  // Ctrl+, opens Settings over whatever window is open (it is on the top layer, styles.css), not only
  // over the grid; not while typing, not while Settings is already open (Keys may be catching a key)
  // and not under Help, which takes every key while it is open.
  const pageRef = useRef(page);
  pageRef.current = page;
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey) || e.key !== "," || e.altKey) return;
      const t = e.target as HTMLElement | null;
      if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable)) return;
      if (pageRef.current || document.querySelector(".hp-window")) return;
      e.preventDefault();
      e.stopPropagation();
      setPage("appearance");
    };
    // capture, added at start: windows that keep every key to themselves (Needs review) come later
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, []);

  // Esc while Settings is in front closes only what is in front: People over Settings, else Settings,
  // never the place underneath. This listener is added when Photo Review starts, before any window
  // opened later adds its own, so it comes first. Help and the keys window, over Settings, keep
  // their own Esc; a dialog drawn in Settings, an open menu and Keys catching a key keep theirs.
  useEffect(() => {
    const onEsc = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || !pageRef.current) return;
      if (document.querySelector(".hp-window, .kw-window")) return;
      const people = document.querySelector<HTMLElement>(".modal-back.over-top");
      if (people) {
        e.preventDefault();
        e.stopImmediatePropagation();
        people.querySelector<HTMLElement>('.modal-head [aria-label="Close"]')?.click();
        return;
      }
      if (capture.on || document.querySelector(".st-window .modal-back, .st-window .pp-window, .st-window .popover")) return;
      e.preventDefault();
      e.stopImmediatePropagation();
      setPage(null);
    };
    window.addEventListener("keydown", onEsc, true);
    return () => window.removeEventListener("keydown", onEsc, true);
  }, []);

  // A link in Settings to another place (Open Utilities…) closes Settings, so the place shows; its own
  // pages and People… keep it open.
  useEffect(() => {
    const onCommand = (e: Event) => {
      const command = (e as CustomEvent<string>).detail;
      if (command !== "file.settings" && !command.startsWith("settings.")) setPage(null);
    };
    window.addEventListener("pyphoto:menu", onCommand);
    return () => window.removeEventListener("pyphoto:menu", onCommand);
  }, []);

  // People… opens over Settings (--z-over-top); closing it comes back to Settings.
  const element = page ? <SettingsWindow page={page} onPage={setPage} theme={theme} marks={marks} onPeople={onPeople} onClose={() => setPage(null)} /> : null;
  return { open, element, pages: visiblePages(holidaysOn) };
}
