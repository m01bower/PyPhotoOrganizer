/** The screens' root: messages, the first-start Setup screen when the library has no folders yet (CC-059), then Photo Review (the main window).
 * At /?photo=<id> the page is one photo (or video) in its own window instead (CC-070, viewer/PhotoWindow.tsx). */
import { useEffect } from "react";
import { PhotoReview } from "./PhotoReview";
import { SetupGate } from "./setup/SetupGate";
import { NoticeProvider } from "./state/notices";
import { PhotoWindow } from "./viewer/PhotoWindow";
import { ownWindowPhoto } from "./viewer/ownWindow";

/**
 * Ctrl+A outside the photos and a text box does nothing: the browser's own turned all the words on the page blue.
 * The browser is stopped when it starts to select, not at the key: every window still gets the key itself.
 */
export function useNoSelectAll(): void {
  useEffect(() => {
    let pressed = false;
    const key = (e: KeyboardEvent) => {
      const t = e.target instanceof HTMLElement ? e.target : null;
      if (!(e.ctrlKey || e.metaKey) || e.key.toLowerCase() !== "a" || t?.closest("input, textarea, [contenteditable]")) return;
      pressed = true;
      setTimeout(() => (pressed = false), 0);
    };
    const select = (e: Event) => pressed && e.preventDefault();
    window.addEventListener("keydown", key, true);
    document.addEventListener("selectstart", select, true);
    return () => {
      window.removeEventListener("keydown", key, true);
      document.removeEventListener("selectstart", select, true);
    };
  }, []);
}

export function App() {
  useNoSelectAll();
  const own = ownWindowPhoto();
  if (own !== null) {
    return (
      <NoticeProvider>
        <PhotoWindow photoId={own} />
      </NoticeProvider>
    );
  }
  return (
    <NoticeProvider>
      <SetupGate>
        <PhotoReview />
      </SetupGate>
    </NoticeProvider>
  );
}
