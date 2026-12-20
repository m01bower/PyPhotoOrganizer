/**
 * Utilities › Watched folders (CC-077): the folders the operator chose to watch, at the top of the utility,
 * each with its own choices; Add a watched folder; below the list Run now and the last run in plain words.
 *
 * What: imports.list_watched_folders, add_watched_folder, update_watched_folder (each choice saves at once),
 * remove_watched_folder. Per folder: Album (none, an album picked, or a folder-tree album where new
 * subfolders become folders with path tags), Originals (Copy, or Move with its plain warning), Owner, New
 * photos (wait for approval or go straight in), When (on the schedule, or only when run), On or Paused.
 * Why: Import is one-time; a folder is looked at again by itself only when it is watched here.
 * Controls are never greyed out: a choice that cannot be made says why when clicked.
 */
import { useLibraryVersion } from "../state/changes";
import { Eye, FolderOpen, FolderPlus, Play, Trash2 } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { ApiCallError, call } from "../api/client";
import type { AlbumTarget, JobStatus, Person, WatchedFolder, WatchedFolderChanges, WatchedFolders } from "../api/types";
import { chooseFolderPath, hasFolderPicker } from "../components/FolderChooser";
import { useNotices } from "../state/notices";
import { ACTIVE_STATES, when } from "./words";

export const MOVE_WARNING = "Files dropped here will be moved into your library and removed from this folder after they're checked.";
export const MOVE_WAIT_NOTE = "While new photos wait for approval, their files stay in this folder.";
const REVIEW_OFF =
  "Wait for my approval is off. Turn it on in Settings › Features first; until then this folder can only go straight in.";

const plain = (e: unknown): string => (e instanceof ApiCallError ? e.plain : e instanceof Error ? e.message : String(e));

/** "3 new photos", "1 new photo", "Can't be reached now". */
function newWords(f: WatchedFolder): string {
  if (!f.is_reachable) return "Can't be reached now (is the disk connected?)";
  if (f.new_photo_count === null) return "";
  if (f.new_photo_count === 0) return "Nothing new";
  return `${f.new_photo_count.toLocaleString()} new ${f.new_photo_count === 1 ? "photo" : "photos"} waiting to be brought in`;
}

export function WatchedFoldersPane({ runNow, job, openImportHistory }: {
  runNow?: () => void;
  job: JobStatus | null;
  openImportHistory: () => void;
}) {
  const { notify, fail } = useNotices();
  const pick = hasFolderPicker();
  const [data, setData] = useState<WatchedFolders | null>(null);
  const [people, setPeople] = useState<Person[]>([]);
  const [albums, setAlbums] = useState<AlbumTarget[]>([]);
  const [typed, setTyped] = useState("");
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setData(await call("imports/list_watched_folders", {}));
    } catch (e) {
      fail(e, "Listing the watched folders");
    }
  }, [fail]);

  const version = useLibraryVersion("sources", "settings", "albums");
  useEffect(() => {
    void load();
    call("settings/list_people", {})
      .then(setPeople)
      .catch(() => setPeople([]));
    call("albums/list_album_targets", {})
      .then(setAlbums)
      .catch(() => setAlbums([]));
  }, [load, version]);

  // A run that ends changes the counts and the last run's words.
  const running = job != null && ACTIVE_STATES.includes(job.state);
  const jobKey = job ? `${job.job_id}:${job.state}` : "";
  useEffect(() => {
    if (jobKey && !running) void load();
  }, [jobKey, running, load]);

  const add = async (folder: string) => {
    setError(null);
    try {
      const w = await call("imports/add_watched_folder", { folder, changes: null });
      notify(`${w.name} is watched now. New photos dropped into it come in at the next run.`, "done");
      setTyped("");
      void load();
    } catch (e) {
      setError(e instanceof ApiCallError && e.code === "CONFLICT" ? `That folder can't be watched: ${e.message.replace(/\.$/, "")}.` : `That folder can't be watched: ${plain(e)}.`);
    }
  };

  const chooseFolder = async () => {
    if (!pick) {
      if (!typed.trim()) setError("Type the full path of the folder to watch first, such as /home/you/Scans.");
      else await add(typed.trim());
      return;
    }
    try {
      const folder = await chooseFolderPath({ lead: "This folder will be watched:", title: "Choose a folder to watch" });
      if (folder) await add(folder);
    } catch (e) {
      setError(`The folder picker did not open: ${plain(e)}.`);
    }
  };

  const folders = data?.folders ?? [];
  return (
    <div className="ut-wf">
      <section className="ut-wf-list" aria-label="Your watched folders">
        <h3>Your watched folders</h3>
        <p className="muted">
          New photos dropped into these folders are brought in by themselves, each folder with its own choices. Import (in the Import window) looks at a
          folder once; tick it there again to look again.
        </p>
        {data === null ? (
          <p className="muted">Loading…</p>
        ) : folders.length === 0 ? (
          <div className="ut-empty" role="note">
            <strong>No folders are watched yet</strong>
            <p>Add a folder, such as the one your scanner or phone saves into.</p>
          </div>
        ) : (
          folders.map((f) => (
            <FolderCard key={f.watch_id} folder={f} people={people} albums={albums} reviewAvailable={data.review_available} onChanged={() => void load()} />
          ))
        )}
        <div className="ut-wf-add">
          {!pick && (
            <input
              className="input wide"
              aria-label="Folder to watch"
              placeholder="The full path, such as /home/you/Scans"
              value={typed}
              onChange={(e) => setTyped(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && void chooseFolder()}
            />
          )}
          <button className="btn ut-wf-big" onClick={() => void chooseFolder()}>
            <FolderPlus size={18} aria-hidden /> Add a watched folder…
          </button>
        </div>
        {error && (
          <p className="st-error" role="alert">
            {error}
          </p>
        )}
      </section>

      <section className="ut-wf-run" aria-label="Run the watched folders">
        <div className="row-gap">
          <button className="btn primary ut-wf-big" onClick={() => (folders.length ? runNow?.() : notify("Add a watched folder first: there is nothing to look at yet."))}>
            <Play size={18} aria-hidden /> Run now
          </button>
          <span className="muted">Looks at every folder that is on, now.</span>
        </div>
        <div className="ut-wf-last" aria-label="The last run">
          <strong>Last run</strong> <span className="muted">{when(data?.last_run)}</span>
          {data && data.last_run_words.length > 0 ? (
            <ul>
              {data.last_run_words.map((w, i) => (
                <li key={i}>{w}</li>
              ))}
            </ul>
          ) : (
            <p className="muted">{data?.last_run ? "Nothing was looked at." : "Not run yet."}</p>
          )}
          <button className="link" onClick={openImportHistory}>
            Every run is also in Import history
          </button>
        </div>
      </section>
    </div>
  );
}

function FolderCard({ folder: f, people, albums, reviewAvailable, onChanged }: {
  folder: WatchedFolder;
  people: Person[];
  albums: AlbumTarget[];
  reviewAvailable: boolean;
  onChanged: () => void;
}) {
  const { notify, fail } = useNotices();
  const [clash, setClash] = useState<{ album_id: number; name: string } | null>(null);
  const [rename, setRename] = useState<string | null>(null);
  const [confirmRemove, setConfirmRemove] = useState(false);
  const [albumPick, setAlbumPick] = useState<number | null>(f.album_mode === "album" ? f.album_id : null);

  const change = async (changes: WatchedFolderChanges, done?: string) => {
    try {
      await call("imports/update_watched_folder", { watch_id: f.watch_id, changes });
      setClash(null);
      setRename(null);
      if (done) notify(done, "done");
      onChanged();
    } catch (e) {
      if (e instanceof ApiCallError && e.code === "CONFLICT" && typeof e.details.album_id === "number") {
        setClash({ album_id: e.details.album_id, name: String(e.details.name ?? "") });
        return;
      }
      fail(e, `Changing ${f.name}`);
    }
  };

  const review = (wait: boolean) => {
    if (wait && !reviewAvailable) return notify(REVIEW_OFF, "warn");
    void change({ review_first: wait });
  };

  const pickAlbum = (id: number | null) => {
    setAlbumPick(id);
    if (id !== null) void change({ album_mode: "album", album_id: id });
  };

  const remove = async () => {
    try {
      await call("imports/remove_watched_folder", { watch_id: f.watch_id });
      notify(`${f.name} is not watched any more. Its photos and import history stay.`, "done");
      onChanged();
    } catch (e) {
      fail(e, `Removing ${f.name}`);
    }
  };

  const name = (n: string) => `wf-${f.watch_id}-${n}`;
  return (
    <article className={`ut-wf-card${f.enabled ? "" : " paused"}`} aria-label={`Watched folder ${f.name}`}>
      <header className="ut-wf-head">
        <Eye size={20} aria-hidden />
        <div className="ut-wf-title">
          <strong>{f.name}</strong>
          {f.folder && <span className="mono muted ut-wf-path">{f.folder}</span>}
          <span className={f.is_reachable ? "muted" : "ut-result warn"}>{newWords(f)}</span>
        </div>
        <button
          className={`btn ut-wf-onoff${f.enabled ? " on" : ""}`}
          role="switch"
          aria-checked={f.enabled}
          onClick={() => void change({ enabled: !f.enabled }, f.enabled ? `${f.name} is paused. Its choices are kept.` : `${f.name} is on again.`)}
        >
          {f.enabled ? "On" : "Paused"}
        </button>
        <button className="btn ghost" aria-label={`Stop watching ${f.name}`} title="Stop watching" onClick={() => setConfirmRemove(true)}>
          <Trash2 size={16} aria-hidden />
        </button>
      </header>
      {confirmRemove && (
        <div className="bk-confirm" role="alertdialog" aria-label="Stop watching">
          <p>Stop watching {f.name}? Nothing is deleted: its photos and import history stay.</p>
          <div className="bk-buttons">
            <button className="btn primary" onClick={() => void remove()}>
              Stop watching
            </button>
            <button className="btn" onClick={() => setConfirmRemove(false)}>
              Keep it
            </button>
          </div>
        </div>
      )}
      <div className="ut-wf-grid">
        <span className="ut-wf-label">Album</span>
        <div role="radiogroup" aria-label={`Album for ${f.name}`} className="ut-wf-choices">
          <label className="check-line">
            <input type="radio" name={name("album")} checked={f.album_mode === "none"} onChange={() => void change({ album_mode: "none" })} /> No album
          </label>
          <label className="check-line">
            <input
              type="radio"
              name={name("album")}
              checked={f.album_mode === "album"}
              onChange={() => (albumPick !== null ? pickAlbum(albumPick) : notify("Pick the album in the list beside it first.", "warn"))}
            />{" "}
            Add to an album:
            <select
              className="input"
              aria-label={`Album the new photos of ${f.name} go to`}
              value={f.album_mode === "album" && f.album_id !== null ? String(f.album_id) : albumPick !== null ? String(albumPick) : ""}
              onChange={(e) => pickAlbum(e.target.value ? Number(e.target.value) : null)}
            >
              <option value="">Pick an album…</option>
              {albums.map((a) => (
                <option key={a.album_id} value={a.album_id}>
                  {a.path.length ? a.path.join(" › ") : a.name}
                </option>
              ))}
            </select>
          </label>
          <label className="check-line">
            <input type="radio" name={name("album")} checked={f.album_mode === "folder_tree"} onChange={() => void change({ album_mode: "folder_tree" })} /> Make it a
            folder-tree album: new folders dropped in become folders of the album
            {f.album_mode === "folder_tree" && f.album_name ? ` ${f.album_name}` : ""}, and their photos are tagged with the folder path
          </label>
          {clash && (
            <div className="bk-confirm" role="alertdialog" aria-label="An album with that name exists">
              <p>An album called {clash.name} already exists. Add the new photos to it, or give this folder another name?</p>
              <div className="bk-buttons">
                <button className="btn primary" onClick={() => void change({ album_mode: "folder_tree", album_id: clash.album_id })}>
                  Add them to {clash.name}
                </button>
                <button className="btn" onClick={() => setRename(f.name)}>
                  Choose another name
                </button>
              </div>
              {rename !== null && (
                <div className="bk-chooser">
                  <input className="input" aria-label="New name for the album" value={rename} onChange={(e) => setRename(e.target.value)} />
                  <button className="btn primary" onClick={() => (rename.trim() ? void change({ name: rename.trim(), album_mode: "folder_tree" }) : notify("Type a name first."))}>
                    Use this name
                  </button>
                </div>
              )}
            </div>
          )}
        </div>

        <span className="ut-wf-label">Originals</span>
        <div role="radiogroup" aria-label={`Originals of ${f.name}`} className="ut-wf-choices">
          <label className="check-line">
            <input type="radio" name={name("orig")} checked={f.originals === "copy"} onChange={() => void change({ originals: "copy" })} /> Copy: the files stay in the
            folder
          </label>
          <label className="check-line">
            <input type="radio" name={name("orig")} checked={f.originals === "move"} onChange={() => void change({ originals: "move" })} /> Move
          </label>
          {f.originals === "move" && (
            <p className="ut-wf-warn" role="note">
              {MOVE_WARNING}
              {f.review_first ? ` ${MOVE_WAIT_NOTE}` : ""}
            </p>
          )}
        </div>

        <span className="ut-wf-label">Whose photos</span>
        <div>
          <select
            className="input"
            aria-label={`Whose photos ${f.name} holds`}
            value={String(f.owner_id)}
            onChange={(e) => void change({ owner_id: Number(e.target.value) })}
          >
            {(people.length ? people : [{ person_id: f.owner_id, name: "Me", is_operator: true, created: "" }]).map((p) => (
              <option key={p.person_id} value={p.person_id}>
                {p.is_operator && p.name.trim().toLowerCase() !== "me" ? `${p.name} (me)` : p.name}
              </option>
            ))}
          </select>
        </div>

        <span className="ut-wf-label">New photos</span>
        <div role="radiogroup" aria-label={`New photos from ${f.name}`} className="ut-wf-choices">
          <label className="check-line">
            <input type="radio" name={name("review")} checked={f.review_first} onChange={() => review(true)} /> Wait for my approval (in Waiting for approval)
          </label>
          <label className="check-line">
            <input type="radio" name={name("review")} checked={!f.review_first} onChange={() => review(false)} /> Go straight into the library
          </label>
        </div>

        <span className="ut-wf-label">When</span>
        <div role="radiogroup" aria-label={`When ${f.name} is looked at`} className="ut-wf-choices">
          <label className="check-line">
            <input type="radio" name={name("when")} checked={f.run_when === "schedule"} onChange={() => void change({ run_when: "schedule" })} /> On the schedule (Schedule…
            above), and with Run now
          </label>
          <label className="check-line">
            <input type="radio" name={name("when")} checked={f.run_when === "manual"} onChange={() => void change({ run_when: "manual" })} /> Only when I click Run now
          </label>
        </div>

        <span className="ut-wf-label">Last run</span>
        <span className="muted">{f.last_run_words ? `${when(f.last_run)}: ${f.last_run_words}` : "Not looked at yet."}</span>
      </div>
      {!f.folder && (
        <p className="muted">
          <FolderOpen size={14} aria-hidden /> This computer does not know where this folder is.
        </p>
      )}
    </article>
  );
}
