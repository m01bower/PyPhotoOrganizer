/**
 * Shows the Setup screen before anything else while the library has no folders (CC-059), and lets
 * the rest of the app open it again (useSetupScreen) while nothing is archived yet.
 *
 * What: storage.get_setup at start; needed shows SetupScreen in place of the app. "Not now" goes on
 * to the app, whose Getting started card and Import offer Setup again. When the library is set up but
 * any of its four folders is not where it was (a renamed base folder), "We can't find your folders"
 * (FindFolders, CC-083) comes first instead.
 * Why: a first start must not import into a folder nobody chose.
 */
import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { call } from "../api/client";
import { useNotices } from "../state/notices";
import type { MissingFolder } from "../api/types";
import { FindFolders } from "./FindFolders";
import { SetupScreen } from "./SetupScreen";
import { COUNTRIES_TITLE, CountryChooser } from "../map/CountryChooser";

const SetupContext = createContext<{ openSetup: () => void } | null>(null);

/** Opens the Setup screen; null outside the gate (tests of single screens). */
export function useSetupScreen(): { openSetup: () => void } | null {
  return useContext(SetupContext);
}

export function SetupGate({ children }: { children: ReactNode }) {
  const [showing, setShowing] = useState(false);
  /** After the folders: "Which countries do you want in more detail?" (CC-099), asked once. */
  const [countries, setCountries] = useState(false);
  const [missing, setMissing] = useState<MissingFolder[]>([]);
  const { notify } = useNotices();
  useEffect(() => {
    let live = true;
    call("storage/get_setup", {})
      .then(async (s) => {
        if (!live) return;
        if (s.needed) return setShowing(true);
        const lost = await call("storage/list_missing_folders", {});
        if (live) setMissing(lost);
      })
      .catch(() => undefined);              // the app itself says what is missing
    return () => {
      live = false;
    };
  }, []);
  return (
    <SetupContext.Provider value={{ openSetup: () => setShowing(true) }}>
      {countries ? (
        <main className="setup" aria-label="Choose the map">
          <section className="setup-card">
            <h1>{COUNTRIES_TITLE}</h1>
            <p className="setup-lead">Your folders are ready. The map, to see where your photos were taken:</p>
            <CountryChooser
              onStarted={() => {
                setCountries(false);
                notify("The map downloads in the background. Import photos with the Import tab, or press Ctrl+I.", "done");
              }}
              onSkip={() => {
                setCountries(false);
                notify("Your folders are ready. Import photos with the Import tab, or press Ctrl+I.", "done");
              }}
            />
          </section>
        </main>
      ) : showing ? (
        <SetupScreen
          onDone={() => {
            setShowing(false);
            setCountries(true);
          }}
          onLater={() => setShowing(false)}
        />
      ) : missing.length ? (
        <FindFolders
          missing={missing}
          onFound={() => {
            setMissing([]);
            notify("Your folders are found again. Nothing was moved.", "done");
          }}
          onLater={() => setMissing([])}
        />
      ) : (
        children
      )}
    </SetupContext.Provider>
  );
}
