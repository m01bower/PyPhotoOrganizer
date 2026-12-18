/**
 * The export folder after an export: its name for the notice (only the name is shown, D-30), and
 * Show folder, which opens it in the file manager through the desktop's bridge
 * (window.pyphotoDesktop.showPickedFolder, v2/desktop preload). The desktop opens only a folder
 * chosen with Choose… this session; anything else is explained instead.
 */
import type { Tone } from "../state/notices";

type Notify = (text: string, tone?: Tone) => void;

interface FolderBridge {
  showPickedFolder?: (folder: string) => Promise<boolean>;
}

/** "Lightroom in" from "/media/Photos/Lightroom in/" (or C:\Photos\Lightroom in). */
export function folderName(path: string): string {
  const parts = path.trim().split(/[\\/]+/).filter(Boolean);
  return parts.length ? parts[parts.length - 1] : path.trim();
}

/** Open the folder in the file manager, or say why it cannot be opened from here. */
export async function showFolder(path: string, name: string, notify: Notify): Promise<void> {
  const bridge = (window as unknown as { pyphotoDesktop?: FolderBridge }).pyphotoDesktop;
  if (!bridge || typeof bridge.showPickedFolder !== "function") {
    notify(`Opening a folder needs the desktop app. The photos are in ${name}.`);
    return;
  }
  try {
    if (!(await bridge.showPickedFolder(path)))
      notify(`The app opens only folders chosen with Choose…, and ${name} could not be opened. Open it in your file manager.`, "warn");
  } catch {
    notify(`${name} could not be opened. Open it in your file manager.`, "warn");
  }
}
