/**
 * Shows the Setup screen before anything else while the library has no folders (CC-059), and lets
 * the rest of the app open it again (useSetupScreen) while nothing is archived yet.
 *
 * What: storage.get_setup at start; needed shows SetupScreen in place of the app. "Not now" goes on
 * to the app, whose Getting started card and Import offer Setup again.
 * Why: a first start must not import into a folder nobody chose.
 */
import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { call } from "../api/client";
import { useNotices } from "../state/notices";
import { SetupScreen } from "./SetupScreen";

const SetupContext = createContext<{ openSetup: () => void } | null>(null);

/** Opens the Setup screen; null outside the gate (tests of single screens). */
export function useSetupScreen(): { openSetup: () => void } | null {
  return useContext(SetupContext);
}

export function SetupGate({ children }: { children: ReactNode }) {
  const [showing, setShowing] = useState(false);
  const { notify } = useNotices();
  useEffect(() => {
    let live = true;
    call("storage/get_setup", {})
      .then((s) => live && s.needed && setShowing(true))
      .catch(() => undefined);              // the app itself says what is missing
    return () => {
      live = false;
    };
  }, []);
  return (
    <SetupContext.Provider value={{ openSetup: () => setShowing(true) }}>
      {showing ? (
        <SetupScreen
          onDone={() => {
            setShowing(false);
            notify("Your folders are ready. Import photos with the Import tab, or press Ctrl+I.", "done");
          }}
          onLater={() => setShowing(false)}
        />
      ) : (
        children
      )}
    </SetupContext.Provider>
  );
}
