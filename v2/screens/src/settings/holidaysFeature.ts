/**
 * Whether an optional feature is on (Settings › Features), kept up to date while a screen is open.
 */
import { useCallback, useEffect, useState } from "react";
import { call } from "../api/client";
import type { Feature } from "../api/types";
import { useLibraryVersion } from "../state/changes";

/** Asks about each optional feature; unknown ones count as on. */
export function useFeatures(): (f: Feature) => boolean {
  const [off, setOff] = useState<Set<Feature>>(new Set());
  const version = useLibraryVersion("settings");
  useEffect(() => {
    let live = true;
    call("settings/get_features", {})
      .then((fs) => live && setOff(new Set(fs.filter((f) => !f.on).map((f) => f.feature))))
      .catch(() => undefined); // unknown: show everything
    return () => {
      live = false;
    };
  }, [version]);
  return useCallback((f: Feature) => !off.has(f), [off]);
}

/** Whether tags are used: off hides the tag tree, tag filters and tag editing everywhere (Spec 3, Features page). */
export function useTagsOn(): boolean {
  return useFeatures()("tags");
}

/** Whether the Holidays page and its Settings menu item show; the page itself says when Holidays is off. */
export function useHolidaysOn(): boolean {
  return useFeatures()("holidays");
}
