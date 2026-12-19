/**
 * The note shown the first time someone straightens a photo (CC-079), and again from the "?" beside
 * Straighten: straightening stays in the app until the photo is exported or Apply rotations is used.
 */
import { HelpCircle, Info } from "lucide-react";
import { useCallback, useState } from "react";

export const STRAIGHTEN_NOTE =
  "Straightening is kept in this app only. Your photo file is not changed, so you can undo it at any time. Other programs (Google Photos, Windows, a phone) will still show the photo as it was. When you export the photo, or use Apply rotations, the straightened picture is drawn in. The corners are cut a little to keep it rectangular, and a new copy is saved. Your original is kept.";
const SEEN_KEY = "pyphoto.straightenNoteSeen";

function seen(): boolean {
  try {
    return localStorage.getItem(SEEN_KEY) === "1";
  } catch {
    return false;
  }
}

/** Whether the note shows; firstTime() opens it only once (ever, on this computer); ask() opens it again. */
export function useStraightenNote() {
  const [open, setOpen] = useState(false);
  const firstTime = useCallback(() => {
    if (seen()) return;
    try {
      localStorage.setItem(SEEN_KEY, "1");
    } catch {
      /* a browser that keeps nothing: the note shows each time */
    }
    setOpen(true);
  }, []);
  return { open, firstTime, ask: () => setOpen(true), close: () => setOpen(false) };
}

export function StraightenHelpButton({ onClick }: { onClick: () => void }) {
  return (
    <button className="ed-help" aria-label="About straightening" title="About straightening" onClick={onClick}>
      <HelpCircle size={16} aria-hidden="true" />
    </button>
  );
}

export function StraightenNote({ onClose }: { onClose: () => void }) {
  return (
    <div className="ed-straighten-note" role="note" aria-label="About straightening">
      <Info size={16} aria-hidden="true" />
      <p>{STRAIGHTEN_NOTE}</p>
      <button className="btn" onClick={onClose}>
        Got it
      </button>
    </div>
  );
}
