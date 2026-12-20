/**
 * Just imported, when it shows no photo: why, in plain words, from the newest import
 * ("Your last import added no new photos: the 37 photos it found were all already in the archive"),
 * with the way to Import history and to a new import. Never just an empty grid.
 */
import { useLibraryVersion } from "../state/changes";
import { useEffect, useState } from "react";
import { Info } from "lucide-react";
import { call } from "../api/client";
import type { ImportSession } from "../api/types";
import { justImportedWords, lookedFor } from "./result";

export function JustImportedNote() {
  const [words, setWords] = useState<string | null>(null);
  const version = useLibraryVersion("photos", "sources");
  useEffect(() => {
    let live = true;
    Promise.all([call("imports/list_import_sessions", { page_size: 20 }), lookedFor()])
      .then(([page, endings]) => live && setWords(justImportedWords(page.items as ImportSession[], endings)))
      .catch(() => live && setWords("Just imported shows the photos of your recent imports."));
    return () => {
      live = false;
    };
  }, [version]);
  return (
    <span className="iw-just-imported" role="status">
      {words ?? "Looking at your last import…"}
    </span>
  );
}

/**
 * Above Just imported when it does show photos but the newest import brought none: says so, so the
 * photos of earlier imports are not taken for the last one's. Nothing when the last import added photos.
 */
export function JustImportedBanner() {
  const [words, setWords] = useState<string | null>(null);
  const version = useLibraryVersion("photos", "sources");
  useEffect(() => {
    let live = true;
    Promise.all([call("imports/list_import_sessions", { page_size: 20 }), lookedFor()])
      .then(([page, endings]) => {
        const items = page.items as ImportSession[];
        const last = items.filter((s) => s.job_id === items[0]?.job_id);
        const brought = last.reduce((n, s) => n + s.totals.added + s.totals.waiting, 0);
        if (live && last.length && !brought && !last.some((s) => s.state === "running" || s.state === "paused")) {
          setWords(`${justImportedWords(items, endings)} The photos below are from your earlier recent imports.`);
        } else if (live) setWords(null);
      })
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [version]);
  if (!words) return null;
  return (
    <div className="just-imported-banner" role="status">
      <Info size={15} aria-hidden="true" /> <span>{words}</span>
    </div>
  );
}
