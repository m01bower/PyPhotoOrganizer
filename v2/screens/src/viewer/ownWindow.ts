/**
 * "Open in its own window" (Spec 7, Preview; CC-070): one photo, or one video playing, in a window of
 * its own, to put on a second screen or keep beside the app.
 *
 * In the desktop app the page asks the desktop (window.pyphotoDesktop.openPhotoWindow, v2/desktop
 * preload): the page names only the photo; the desktop opens a second locked-down window on this page
 * with ?photo=<id> (PhotoWindow.tsx). A window may not open windows by itself there, so a plain link
 * (target=_blank) did nothing. In a browser it opens a new tab on the same address.
 */
type WindowBridge = (photoId: number) => Promise<{ ok: boolean; reason?: string }>;

/** The address of a photo's own window: this page with ?photo=<id>. */
export function ownWindowPath(photoId: number): string {
  return `/?photo=${photoId}`;
}

/** The photo this page shows on its own (?photo=<id>), or null for the whole app. */
export function ownWindowPhoto(search: string = window.location.search): number | null {
  const raw = new URLSearchParams(search).get("photo");
  if (!raw || !/^\d{1,15}$/.test(raw)) return null;
  const id = Number(raw);
  return id > 0 ? id : null;
}

/** Open one photo in its own window. Resolves false (after saying why) when it could not. */
export async function openOwnWindow(photoId: number, notify: (text: string, tone?: "info" | "warn") => void): Promise<boolean> {
  const bridge = (window as unknown as { pyphotoDesktop?: { openPhotoWindow?: WindowBridge } }).pyphotoDesktop;
  if (bridge && typeof bridge.openPhotoWindow === "function") {
    try {
      const r = await bridge.openPhotoWindow(photoId);
      if (r?.ok) return true;
    } catch {
      // said below
    }
    notify("The photo could not be opened in its own window. Try again.", "warn");
    return false;
  }
  const opened = window.open(ownWindowPath(photoId), "_blank", "noopener");
  // noopener gives back null even when the tab opened; only a pop-up blocker stops it, which the browser shows.
  void opened;
  return true;
}
