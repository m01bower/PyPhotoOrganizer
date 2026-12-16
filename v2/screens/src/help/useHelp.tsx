/**
 * Photo Review's hook into Help (Spec 7, Help), so its own code holds one small block:
 * - F1 anywhere opens the Help page about the window in front (context.ts);
 * - open(page?): Help › Help (the start page) and Help › Copy or Move: your originals;
 * - logFolderItem: Help › Show log folder, through the desktop bridge (v2/desktop preload);
 * - element: the Help window, rendered once at the end of Photo Review.
 *
 * Its key listener is added when Photo Review starts, before any window opened later adds its
 * own, so while Help is open it takes every key first: Esc closes Help, Enter in the search opens
 * the first result, and no key reaches the windows underneath.
 */
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import type { MenuItem } from "../components/MenuBar";
import { useNotices } from "../state/notices";
import { pageForWindow } from "./context";
import { HelpWindow } from "./HelpWindow";

interface LogBridge {
  showLogFolder?: () => Promise<unknown>;
}

/** The desktop wrapper's Show log folder, or null in a browser. */
function desktopLogFolder(): (() => Promise<unknown>) | null {
  const bridge = (window as unknown as { pyphotoDesktop?: LogBridge }).pyphotoDesktop;
  return bridge && typeof bridge.showLogFolder === "function" ? bridge.showLogFolder : null;
}

export function useHelp(): {
  open: (page?: string) => void;
  logFolderItem: MenuItem;
  element: ReactNode;
} {
  const { notify, fail } = useNotices();
  /** undefined: closed; null: the start page; otherwise a page id. */
  const [page, setPage] = useState<string | null | undefined>(undefined);
  const shown = useRef(false);
  shown.current = page !== undefined;
  const onEnter = useRef<() => void>(() => undefined);

  const open = useCallback((p?: string) => setPage(p ?? null), []);
  const close = useCallback(() => setPage(undefined), []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (shown.current) {
        e.stopImmediatePropagation();
        if (e.key === "Escape") {
          e.preventDefault();
          setPage(undefined);
        } else if (e.key === "F1") e.preventDefault();
        else if (e.key === "Enter" && (e.target as HTMLElement | null)?.id === "help-search") {
          e.preventDefault();
          onEnter.current();
        }
      } else if (e.key === "F1") {
        e.preventDefault();
        e.stopImmediatePropagation();
        setPage(pageForWindow());
      }
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, []);

  const showLogFolder = useCallback(() => {
    const bridge = desktopLogFolder();
    if (bridge) {
      bridge().catch((e) => fail(e, "Show log folder"));
      return;
    }
    notify("The log folder opens from the desktop app. In a browser, the engine's messages go to the window it was started from.", "info", {
      label: "Where things are kept",
      run: () => setPage("where-kept"),
    });
  }, [notify, fail]);

  const runCommand = useCallback((command: string) => {
    setPage(undefined);
    window.dispatchEvent(new CustomEvent("pyphoto:menu", { detail: command }));
  }, []);

  const element =
    page === undefined ? null : (
      <HelpWindow page={page} onPage={setPage} onClose={close} onCommand={runCommand} onEnter={onEnter} />
    );

  return { open, logFolderItem: { label: "Show log folder", run: showLogFolder }, element };
}
