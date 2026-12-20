/**
 * Photo Review's hook into the Utilities window: opening it (the top bar's Utilities tab) and, once at
 * start, the scheduler notice: if the scheduler service is not running and work is waiting,
 * say so, with Run now (Spec 3, Scheduled jobs).
 */
import { useEffect, useState, type ReactNode } from "react";
import { call } from "../api/client";
import type { UtilityKey } from "../api/types";
import { useNotices } from "../state/notices";
import { FINAL, UtilitiesWindow } from "./UtilitiesWindow";

const WAITING_WORDS: Partial<Record<UtilityKey, (n: number) => string>> = {
  write_to_files: (n) => `${n.toLocaleString()} photo${n === 1 ? " waits" : "s wait"} to be written into their files`,
};

export function useUtilitiesScreens(selectedIds: number[], openImportHistory: () => void, showPhoto?: (photoId: number) => void): {
  open: (start?: UtilityKey) => void;
  /** The window is open (the top bar shows its tab as chosen). */
  shown: boolean;
  close: () => void;
  element: ReactNode;
} {
  const { notify, fail } = useNotices();
  const [shown, setShown] = useState<{ start?: UtilityKey } | null>(null);

  useEffect(() => {
    let live = true;
    call("utilities/get_scheduler_status", {})
      .then((st) => {
        const waiting = st.waiting.filter((w) => w.count > 0).sort((a, b) => b.count - a.count);
        if (!live || st.running || !waiting.length) return;
        const top = waiting[0];
        const words = WAITING_WORDS[top.utility]?.(top.count) ?? `${top.count.toLocaleString()} ${top.count === 1 ? "item waits" : "items wait"} for ${top.utility.replace(/_/g, " ")}`;
        notify(`The scheduler service is not running: ${words}.`, "warn", {
          label: "Run now",
          run: () =>
            void call("utilities/start_utility", { utility: top.utility, options: {} })
              .then(() => notify("Started; its progress is shown at the bottom.", "done", undefined, FINAL[top.utility] ? { final: FINAL[top.utility] } : undefined))
              .catch((e) => fail(e, "Run now")),
        });
      })
      .catch(() => undefined); // an engine without the scheduler says nothing at start
    return () => {
      live = false;
    };
  }, [notify, fail]);

  // Other windows' "Open Utilities" (Settings, Help pages) send file.utilities.
  useEffect(() => {
    const onMenu = (e: Event) => {
      if ((e as CustomEvent<string>).detail === "file.utilities") setShown({});
    };
    window.addEventListener("pyphoto:menu", onMenu);
    return () => window.removeEventListener("pyphoto:menu", onMenu);
  }, []);

  const element = shown ? (
    <UtilitiesWindow
      selectedIds={selectedIds}
      start={shown.start}
      onOpenImportHistory={() => {
        setShown(null);
        openImportHistory();
      }}
      onOpenImport={() => {
        setShown(null);
        window.dispatchEvent(new CustomEvent("pyphoto:menu", { detail: "file.import" }));
      }}
      onOpenDisks={() => {
        setShown(null);
        window.dispatchEvent(new CustomEvent("pyphoto:menu", { detail: "settings.disks" }));
      }}
      onShowPhoto={
        showPhoto &&
        ((id) => {
          setShown(null);
          showPhoto(id);
        })
      }
      onClose={() => setShown(null)}
    />
  ) : null;
  return { open: (start) => setShown({ start }), shown: shown !== null, close: () => setShown(null), element };
}
