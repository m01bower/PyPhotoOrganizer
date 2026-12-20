/**
 * Open a photo's files in the system viewer "just to check things" (CC-056): Open original, Show
 * original in folder, Open archive copy (or the copy in the delete vault), Show archive copy in folder.
 * On the right-click menu of a photo and as small links in the Details panel's Information section (CC-073).
 *
 * The desktop app does the opening (window.pyphotoDesktop.openPhotoFile, v2/desktop preload): the page
 * names only the photo, which file and how; the desktop asks the engine for the path and checks it.
 * In the browser there is no desktop bridge and these items are not shown. Read only: nothing is
 * written, moved or locked.
 */
import { ExternalLink, FolderOpen } from "lucide-react";
import { useEffect, useState } from "react";
import { call } from "../api/client";
import type { PhotoFiles } from "../api/types";
import { useNotices, type Tone } from "../state/notices";

export type Which = "original" | "archive";
export type How = "open" | "folder";
type Notify = (text: string, tone?: Tone) => void;

interface OpenResult {
  ok: boolean;
  reason?: string;
}
type OpenBridge = (request: { photoId: number; which: Which; how: How }) => Promise<OpenResult>;

/** The desktop's opener, or null in the browser. */
export function photoFileOpener(): OpenBridge | null {
  const bridge = (window as unknown as { pyphotoDesktop?: { openPhotoFile?: OpenBridge } }).pyphotoDesktop;
  return bridge && typeof bridge.openPhotoFile === "function" ? bridge.openPhotoFile : null;
}

/** "Open archive copy", or "Open copy in delete vault" while the photo is in the vault. */
export function copyLabel(files: PhotoFiles | null, how: How): string {
  const where = files?.copy_place === "vault" ? "copy in delete vault" : files?.copy_place === "waiting" ? "copy waiting for approval" : "archive copy";
  return how === "open" ? `Open ${where}` : `Show ${where} in folder`;
}

/** Why the file cannot be opened from here, in plain words; null when it is there (unless the desktop found it gone). */
export function missingWords(files: PhotoFiles, which: Which, foundGone = false): string | null {
  const f = which === "original" ? files.original : files.copy;
  if (f.exists && !foundGone) return null;
  if (which === "original") {
    if (!f.path) return "There is no record of where this photo was imported from.";
    return f.folder ? `The original is no longer at ${f.folder}, or that drive isn't connected.` : `The original is no longer at ${f.path}, or that drive isn't connected.`;
  }
  const copy = files.copy_place === "vault" ? "The copy in the delete vault" : "The archive copy";
  if (!f.path) return f.disk_name ? `This computer doesn't know where the disk “${f.disk_name}” is. Connect it, or find it in Settings › Archive and disks.` : `${copy} has no file on record.`;
  return `${copy} is no longer at ${f.folder ?? f.path}, or that drive isn't connected.`;
}

const REFUSED: Record<string, string> = {
  outside: "That file leads outside the archive's folder, so it was not opened.",
  open: "The system has no viewer for that file. Open it from your file manager.",
  engine: "The file's place could not be looked up. Try again.",
  refused: "The app could not open that file.",
};

/** Open or show one of the photo's files, or say why it cannot be. */
export async function openPhotoFile(photoId: number, which: Which, how: How, notify: Notify, known?: PhotoFiles | null): Promise<void> {
  const open = photoFileOpener();
  if (!open) {
    notify("Opening a photo's file needs the desktop app.");
    return;
  }
  let files = known ?? null;
  try {
    files = await call("archive/get_photo_files", { photo_id: photoId });
  } catch {
    if (!files) {
      notify(REFUSED.engine, "warn");
      return;
    }
  }
  const missing = missingWords(files, which);
  if (missing) {
    notify(missing, "warn");
    return;
  }
  try {
    const result = await open({ photoId, which, how });
    if (result?.ok) return;
    if (result?.reason === "missing" || result?.reason === "unknown") notify(missingWords(files, which, true) ?? REFUSED.refused, "warn");
    else notify(REFUSED[result?.reason ?? "refused"] ?? REFUSED.refused, "warn");
  } catch {
    notify(REFUSED.refused, "warn");
  }
}

/** The photo's files, looked up while a photo is shown and the desktop can open them. */
export function usePhotoFiles(photoId: number | null): PhotoFiles | null {
  const [files, setFiles] = useState<PhotoFiles | null>(null);
  const can = !!photoFileOpener();
  useEffect(() => {
    setFiles(null);
    if (!can || photoId == null) return;
    let live = true;
    call("archive/get_photo_files", { photo_id: photoId })
      .then((f) => live && setFiles(f))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [photoId, can]);
  return files;
}

/** Right-click menu items for one photo (shown only in the desktop app). */
export function PhotoFileMenuItems({ photoId, onClose }: { photoId: number; onClose: () => void }) {
  const { notify } = useNotices();
  const files = usePhotoFiles(photoId);
  const items: [string, Which, How][] = [
    ["Open original", "original", "open"],
    ["Show original in folder", "original", "folder"],
    [copyLabel(files, "open"), "archive", "open"],
    [copyLabel(files, "folder"), "archive", "folder"],
  ];
  return (
    <>
      <li className="sep" role="separator" />
      {items.map(([label, which, how]) => (
        <li key={`${which}-${how}`}>
          <button
            className="menu-item"
            onMouseDown={(e) => e.stopPropagation()}
            onClick={() => {
              void openPhotoFile(photoId, which, how, notify, files);
              onClose();
            }}
          >
            <span className="menu-label">{label}</span>
          </button>
        </li>
      ))}
    </>
  );
}

/** The Details panel's links, with a note when the original is not there (shown only in the desktop app). */
export function PhotoFileLinks({ photoId }: { photoId: number }) {
  const { notify } = useNotices();
  const files = usePhotoFiles(photoId);
  if (!photoFileOpener()) return null;
  const gone = files ? missingWords(files, "original") : null;
  const link = (label: string, which: Which, how: How, name = label) => (
    <button className="link small" aria-label={name} onClick={() => void openPhotoFile(photoId, which, how, notify, files)}>
      {how === "open" ? <ExternalLink size={12} aria-hidden="true" /> : <FolderOpen size={12} aria-hidden="true" />} {label}
    </button>
  );
  return (
    <div className="file-links" role="group" aria-label="Open the photo's files">
      <div className="file-links-row">
        {link("Open original", "original", "open")}
        {link("Show in folder", "original", "folder", "Show original in folder")}
      </div>
      <div className="file-links-row">
        {link(copyLabel(files, "open"), "archive", "open")}
        {link("Show in folder", "archive", "folder", copyLabel(files, "folder"))}
      </div>
      {gone && <div className="muted small">{gone}</div>}
    </div>
  );
}
