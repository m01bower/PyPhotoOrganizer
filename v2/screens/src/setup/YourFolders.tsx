/**
 * Settings › Archive and disks: the four folders set up on first start (CC-059), each with its name,
 * what it holds and its place on this computer, and whether it is there. Places are changed with the
 * disk list below (a disk's folder, or a place for the delete vault and prior revisions).
 */
import { useLibraryVersion } from "../state/changes";
import { useEffect, useState } from "react";
import { ApiCallError, call } from "../api/client";
import type { DatabaseCheck, DatabasePlace, SetupFolderCheck } from "../api/types";
import { chooseFolderPath, hasFolderPicker } from "../components/FolderChooser";
import { sizeWords } from "../import/words";
import { DATABASE_WORDS, FOLDER_WORDS } from "./SetupScreen";

const plain = (e: unknown): string => (e instanceof ApiCallError ? e.plain : e instanceof Error ? e.message : String(e));
import "./setup.css";

export function YourFolders() {
  const [folders, setFolders] = useState<SetupFolderCheck[] | null>(null);
  const [db, setDb] = useState<DatabasePlace | null>(null);
  const version = useLibraryVersion("storage");
  useEffect(() => {
    let live = true;
    call("storage/get_setup", {})
      .then((s) => {
        if (!live) return;
        setFolders(s.needed ? [] : s.folders);
        setDb(s.database ?? null);
      })
      .catch(() => live && setFolders([]));
    return () => {
      live = false;
    };
  }, [version]);
  if (!folders || (folders.length === 0 && !db)) return null;
  return (
    <>
    {folders.length > 0 && <section className="your-folders" aria-label="Your folders">
      <h3>Your folders</h3>
      <table className="table">
        <thead>
          <tr>
            <th>Name</th>
            <th>Holds</th>
            <th>Where it is on this computer</th>
            <th>Free</th>
          </tr>
        </thead>
        <tbody>
          {folders.map((f) => (
            <tr key={f.kind}>
              <td>
                <strong>{f.name}</strong>
              </td>
              <td>{FOLDER_WORDS[f.kind].what}</td>
              <td className={f.there ? "" : "st-amber"}>
                <span className="your-folders-path">{f.path || "Not known on this computer"}</span>
                {!f.there && <div className="small">{f.problem ?? "Not there"}</div>}
              </td>
              <td className="your-folders-free">{f.free_bytes != null ? sizeWords(f.free_bytes) : "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="muted small">To move one, click its disk in the list below and choose its new place.</p>
    </section>}
    {db && <DatabaseSection db={db} />}
    </>
  );
}

/** Where the database is, and moving it: a checked copy made when the app opens again (CC-059). */
function DatabaseSection({ db }: { db: DatabasePlace }) {
  const pick = hasFolderPicker();
  const [typed, setTyped] = useState("");
  const [chosen, setChosen] = useState<DatabaseCheck | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [moving, setMoving] = useState<string | null>(null);

  const show = async (folder: string) => {
    setError(null);
    setChosen(null);
    try {
      const c = await call("storage/preview_database_place", { folder });
      if (c.problem) setError(`${c.problem}.`);
      else if (c.same) setError("The database is in that folder already.");
      else setChosen(c);
    } catch (e) {
      setError(`That folder cannot be used: ${plain(e)}.`);
    }
  };
  const choose = async () => {
    if (!db.can_move) {
      setError(`The database cannot be moved: ${db.why_not}.`);
      return;
    }
    if (!pick) {
      if (!typed.trim()) setError("Type the full path of a folder first.");
      else await show(typed.trim());
      return;
    }
    try {
      const folder = await chooseFolderPath({ lead: "The database will be kept in this folder:", title: "Choose the folder for the database: not inside a photo folder" });
      if (folder) await show(folder);
    } catch (e) {
      setError(`The folder picker did not open: ${plain(e)}.`);
    }
  };
  const move = async () => {
    if (!chosen) return;
    try {
      const r = await call("storage/set_database_place", { folder: chosen.folder });
      if (r.restarting) setMoving(r.path);
      setChosen(null);
    } catch (e) {
      setError(`The database was not moved: ${plain(e)}.`);
    }
  };

  return (
    <section className="your-folders" aria-label="The database">
      <h3>The database</h3>
      <p className="muted small">{DATABASE_WORDS}</p>
      <p>
        <span className="your-folders-path">{db.path}</span>
      </p>
      {moving ? (
        <p role="status">PyPhotoOrganizer closes and opens again to move it to <span className="your-folders-path">{moving}</span>.</p>
      ) : (
        <div className="st-place">
          {!pick && (
            <input
              className="input wide"
              aria-label="Folder for the database"
              placeholder="The full path of a folder, not inside a photo folder"
              value={typed}
              onChange={(e) => {
                setTyped(e.target.value);
                setChosen(null);
              }}
            />
          )}
          <button className="btn" onClick={() => void choose()}>
            Move the database…
          </button>
          {chosen && (
            <div className="st-place-confirm" role="group" aria-label="Where the database will go">
              <p>
                The database will be copied, checked, and then used from <span className="your-folders-path">{chosen.path}</span>. The app closes and
                opens again to do it; the old file is kept, renamed “.moved”.
              </p>
              <button className="btn primary" onClick={() => void move()}>
                Move it now
              </button>
            </div>
          )}
          {error && (
            <p className="st-error" role="alert">
              {error}
            </p>
          )}
        </div>
      )}
    </section>
  );
}
