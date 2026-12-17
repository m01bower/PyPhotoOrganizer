/**
 * Whether the Holidays feature is on, for showing the Holidays page in Settings and its Settings menu item
 * only when it is. Read once and again each time Settings › Features changes a switch.
 */
import { useEffect, useState } from "react";
import { call } from "../api/client";

/** Sent by Settings › Features after a feature is turned on or off. */
export const FEATURES_CHANGED = "pyphoto:features-changed";

/** Sent by Settings › Holidays whenever the calendar changes, so the Filter window's Holidays rule follows. */
export const HOLIDAYS_CHANGED = "pyphoto:holidays-changed";

export function useHolidaysOn(): boolean {
  const [on, setOn] = useState(true);
  useEffect(() => {
    let live = true;
    const load = () =>
      call("settings/get_features", {})
        .then((fs) => live && setOn(fs.find((f) => f.feature === "holidays")?.on ?? true))
        .catch(() => undefined); // unknown: keep the page; it says itself when Holidays is off
    void load();
    window.addEventListener(FEATURES_CHANGED, load);
    return () => {
      live = false;
      window.removeEventListener(FEATURES_CHANGED, load);
    };
  }, []);
  return on;
}
