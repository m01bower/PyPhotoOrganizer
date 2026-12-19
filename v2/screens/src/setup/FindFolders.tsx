/**
 * "We can't find your folders" (CC-083): shown at start, before the photos, when the photo archive, videos,
 * prior revisions or delete vault folder is not where it was (the base folder renamed or moved, a disk not
 * connected).
 *
 * What: storage.list_missing_folders says which; Find it… lets the operator point to ONE folder (the renamed
 * base folder, or the folder above it), storage.preview_find_folders shows what was found for each and how,
 * and Use these folders stores them (storage.set_found_folders). A folder still missing (one that was put
 * somewhere else on its own) is asked for by itself with its own Find it…. Try again looks once more (a disk
 * plugged in); Not now goes on to the photos.
 * Why: the operator renamed ~/PyPhotoOrganizer; every folder must be found from one pick, and nothing made or
 * moved. Plain words, big buttons: the audience includes people of 70 and more.
 */
import { useCallback, useEffect, useState } from "react";
import { FolderSearch as SearchIcon } from "lucide-react";
import { ApiCallError, call } from "../api/client";
import type { FolderSearch, MissingFolder } from "../api/types";
import { chooseFolderPath, hasFolderPicker } from "../components/FolderChooser";
import { FOLDER_WORDS } from "./SetupScreen";
import "./setup.css";

const plain = (e: unknown): string => (e instanceof ApiCallError ? e.plain : e instanceof Error ? e.message : String(e));

const HOW: Record<string, string> = {
  marker: "recognised by the note PyPhotoOrganizer keeps in it",
  files: "recognised by your photos in it",
  name: "recognised by its name (it holds no photos yet)",
};

export function FindFolders({ missing, onFound, onLater }: {
  missing: MissingFolder[];
  /** Every folder is found again: go on to the photos. */
  onFound: () => void;
  onLater: () => void;
}) {
  const pick = hasFolderPicker();
  const [lost, setLost] = useState<MissingFolder[]>(missing);
  const [typed, setTyped] = useState("");
  const [seen, setSeen] = useState<FolderSearch | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [said, setSaid] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => setLost(missing), [missing]);

  const look = async (folder: string) => {
    setError(null);
    setSaid(null);
    setSeen(null);
    try {
      const s = await call("storage/preview_find_folders", { folder });
      if (s.found === 0) {
        setError(`None of your folders ${lost.length === 1 ? "is" : "are"} in ${folder}. Choose the folder that holds them.`);
        return;
      }
      setSeen(s);
    } catch (e) {
      setError(`That folder can't be used: ${plain(e)}.`);
    }
  };

  const findIt = async (which?: MissingFolder) => {
    if (busy) return;
    if (!pick) {
      if (!typed.trim()) return setError("Type the full path of the folder first, then press Find it… again.");
      return look(typed.trim());
    }
    try {
      const title = which
        ? `Where is ${which.name} now? Choose that folder, or the folder it is in`
        : "Where are your folders now? Choose the folder that holds them";
      const near = which?.last_path ?? lost[0]?.last_path ?? undefined;
      const folder = await chooseFolderPath({ title, defaultPath: near ?? undefined, lead: "Look for your folders in:" });
      if (folder) await look(folder);
    } catch (e) {
      setError(`The folder picker did not open: ${plain(e)}.`);
    }
  };

  const reload = useCallback(async (): Promise<MissingFolder[]> => {
    const now = await call("storage/list_missing_folders", {});
    setLost(now);
    return now;
  }, []);

  const use = async () => {
    if (!seen || busy) return;
    setBusy(true);
    try {
      const done = await call("storage/set_found_folders", { folder: seen.folder });
      setSeen(null);
      const now = await reload();
      if (now.length === 0) return onFound();
      setSaid(`Found ${done.found === 1 ? "1 folder" : `${done.found} folders`}. ` +
        `${now.length === 1 ? "One is" : `${now.length} are`} still missing: press Find it… beside ${now.length === 1 ? "it" : "each"}.`);
    } catch (e) {
      setError(`The folders were not stored: ${plain(e)}.`);
    } finally {
      setBusy(false);
    }
  };

  const tryAgain = async () => {
    setError(null);
    setSeen(null);
    try {
      const now = await reload();
      if (now.length === 0) return onFound();
      setSaid("Still not there. Check that the disk is connected and switched on, or press Find it….");
    } catch (e) {
      setError(`Could not look again: ${plain(e)}.`);
    }
  };

  const foundFor = new Map((seen?.folders ?? []).map((f) => [f.root_id, f]));
  return (
    <main className="setup" aria-label="Find your folders">
      <section className="setup-card">
        <h1>We can't find your folders</h1>
        <p className="setup-lead">
          {lost.length === 1 ? "This folder is" : "These folders are"} not where {lost.length === 1 ? "it was" : "they were"}. If you renamed or
          moved the folder that holds them, press <strong>Find it…</strong> and choose that one folder: all of them are found at once. Nothing is
          moved or changed on your disk.
        </p>

        <ul className="setup-folders" aria-label="Missing folders">
          {lost.map((m) => {
            const { Icon, what, label } = FOLDER_WORDS[m.kind];
            const f = foundFor.get(m.root_id);
            const tone = f?.found_path ? "ok" : f ? "bad" : "ask";
            return (
              <li key={m.root_id} className={`setup-folder ${tone}`} aria-label={`${m.name}: ${label}`}>
                <Icon size={24} aria-hidden="true" className="setup-icon" />
                <div className="setup-folder-words">
                  <div className="setup-line">
                    <strong className="setup-name-text">{m.name}</strong>
                    <span className="setup-what">{what}</span>
                  </div>
                  <div className="setup-line small">
                    {f?.found_path ? (
                      <span>
                        Found: <span className="setup-path-inline">{f.found_path}</span> ({HOW[f.found_by ?? "name"]})
                      </span>
                    ) : f ? (
                      <span>Not found there{f.problem ? `: ${f.problem}` : ""}.</span>
                    ) : (
                      <span>{m.last_path ? <>It was at <span className="setup-path-inline">{m.last_path}</span></> : "This computer doesn't know where it is yet."}</span>
                    )}
                  </div>
                </div>
                {lost.length > 1 && (
                  <button className="btn setup-btn" onClick={() => void findIt(m)} aria-label={`Find ${m.name}…`}>
                    Find it…
                  </button>
                )}
              </li>
            );
          })}
        </ul>

        {!pick && (
          <div className="setup-base setup-typed">
            <input
              className="input setup-input"
              aria-label="Folder that holds them"
              placeholder="The full path of the folder that holds them, such as /home/you/My photos"
              value={typed}
              onChange={(e) => setTyped(e.target.value)}
            />
          </div>
        )}
        {error && (
          <p className="setup-error" role="alert">
            {error}
          </p>
        )}
        {said && <p role="status">{said}</p>}
        {seen && (
          <p role="status">
            Found {seen.found === 1 ? "1 folder" : `${seen.found} folders`} in {seen.folder}
            {seen.still_missing ? `; ${seen.still_missing} not there` : ""}. Press <strong>Use these folders</strong> to keep using them from there.
          </p>
        )}

        <div className="setup-actions">
          {seen ? (
            <button className="btn primary setup-go" onClick={() => void use()}>
              Use these folders
            </button>
          ) : (
            <button className="btn primary setup-go" onClick={() => void findIt()}>
              <SearchIcon size={20} aria-hidden="true" /> Find it…
            </button>
          )}
          <button className="btn setup-btn" onClick={() => void tryAgain()}>
            Try again
          </button>
          <button className="btn setup-btn" onClick={onLater}>
            Not now
          </button>
        </div>
      </section>
    </main>
  );
}
