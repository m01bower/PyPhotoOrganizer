/**
 * "Last export: <folder> · Show folder" (CC-061): a lasting way to open the folder the newest export went to,
 * in the Export window and in Utilities, after the notice with its Show folder button has faded.
 *
 * The page never hands the desktop a path: the desktop's showLastExportFolder() asks the engine
 * (checkout/get_last_export) where the newest export went and opens it only if it is an existing folder
 * (v2/desktop/src/photofiles.js). The folder's name is shown (D-30); its full path only in a tooltip.
 */
import { useLibraryVersion } from "../state/changes";
import { FolderOpen } from "lucide-react";
import { useEffect, useState } from "react";
import { call } from "../api/client";
import type { LastExport } from "../api/types";
import { dayWords } from "../import/words";
import { useNotices } from "../state/notices";
import { plural } from "./words";
import "./export.css";

type Reason = "refused" | "engine" | "none" | "unknown" | "missing" | "open";

interface LastExportBridge {
  showLastExportFolder?: () => Promise<{ ok: boolean; reason?: Reason }>;
}

/** Why the folder did not open, in plain words. */
export function lastExportWords(reason: Reason | undefined, name: string): string {
  switch (reason) {
    case "none":
      return "Nothing has been exported yet.";
    case "unknown":
      return `This computer does not know where ${name} is. It was exported from another computer.`;
    case "missing":
      return `${name} is not there now: it was moved or removed, or its drive isn't connected.`;
    default:
      return `${name} could not be opened. Open it in your file manager.`;
  }
}

/** The line, or nothing until the engine has said (and nothing when nothing was ever exported). */
export function LastExportLine({ className = "" }: { className?: string }) {
  const { notify } = useNotices();
  const [last, setLast] = useState<LastExport | null | undefined>(undefined);

  const version = useLibraryVersion("copies");
  useEffect(() => {
    let live = true;
    call("checkout/get_last_export", {})
      .then((l) => live && setLast(l))
      .catch(() => live && setLast(null));
    return () => {
      live = false;
    };
  }, [version]);

  if (!last) return null;
  const name = last.destination_name || "The export folder";

  const show = async () => {
    const bridge = (window as unknown as { pyphotoDesktop?: LastExportBridge }).pyphotoDesktop;
    if (!bridge || typeof bridge.showLastExportFolder !== "function") {
      notify(`Opening a folder needs the desktop app. The photos are in ${last.folder ?? name}.`);
      return;
    }
    try {
      const r = await bridge.showLastExportFolder();
      if (!r.ok) notify(lastExportWords(r.reason, name), "warn");
    } catch {
      notify(lastExportWords("open", name), "warn");
    }
  };

  return (
    <p className={`ex-last row-gap ${className}`} role="note" aria-label="Last export">
      <span>
        Last export: <strong title={last.folder ?? undefined}>{name}</strong>
        <span className="muted">
          {" "}
          · {dayWords(last.exported)} · {plural(last.photos, "photo")}
          {!last.exists && " · not there now"}
        </span>
      </span>
      <button className="btn ex-last-show" onClick={() => void show()}>
        <FolderOpen size={15} aria-hidden="true" /> Show folder
      </button>
    </p>
  );
}
