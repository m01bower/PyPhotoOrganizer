/**
 * The first-start Setup screen (CC-059): one base folder, four folders under it (PhotoVault,
 * VideoVault, PhotoRevisions, DeletedVault), and one big button that just works.
 *
 * What: storage.get_setup suggests the base folder (on the disk with the most room); every change is
 * looked at with storage.preview_setup, which says per folder whether it is new, empty or already
 * holds files, its free room, and any problem in plain words. "Change names or places" lets each
 * folder be renamed or put somewhere else with its own folder picker. Set up and start asks before
 * using a folder that already holds files, then storage.set_up_folders makes and records the four.
 * Why: the operator's first start took a folder picker's answer without showing it back and made
 * folders beside it unasked; "this startup needs to be easy, fast and work".
 * Outcome: nothing is made until Set up and start; the full path of every folder is shown first.
 * Layout: each folder is a two-line card (name and what it holds; full path and its state), so the
 * whole form fits a 1280 x 800 window; on a smaller one the buttons stay in a footer that never
 * scrolls away.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { Archive, Database, Film, FolderOpen, History, Trash2 } from "lucide-react";
import { ApiCallError, call } from "../api/client";
import type { DatabaseCheck, DatabasePlace, SetupFolder, SetupFolderCheck, SetupKind } from "../api/types";
import { BackupWhereChooser, WHERE_TITLE } from "../settings/BackupWhere";
import { chooseFolder, chooseFolderPath, hasFolderPicker } from "../components/FolderChooser";
import { sizeWords } from "../import/words";
import "./setup.css";

const plain = (e: unknown): string => (e instanceof ApiCallError ? e.plain : e instanceof Error ? e.message : String(e));
const sentence = (s: string): string => (s ? s[0].toUpperCase() + s.slice(1) : s);
const count = (n: number): string => n.toLocaleString("en-US");

export const KINDS: SetupKind[] = ["archive", "video", "prior_revision", "delete_vault"];
export const DEFAULT_NAMES: Record<SetupKind, string> = {
  archive: "PhotoVault",
  video: "VideoVault",
  prior_revision: "PhotoRevisions",
  delete_vault: "DeletedVault",
};
export const FOLDER_WORDS: Record<SetupKind, { what: string; label: string; Icon: typeof Archive }> = {
  archive: { what: "Your photos, in year, month and day folders", label: "photo archive", Icon: Archive },
  video: { what: "Your videos, kept apart from the photos", label: "videos", Icon: Film },
  prior_revision: { what: "The earlier file of a photo when it is changed (turned, replaced by a better copy)", label: "prior revisions", Icon: History },
  delete_vault: { what: "Photos you delete, kept until you empty it, so a delete can be undone", label: "deleted photos", Icon: Trash2 },
};

/** The separator a path uses: backslashes for a Windows path, else slashes. */
const sepOf = (p: string): string => (p.includes("\\") && !p.includes("/") ? "\\" : "/");

export function joinPath(dir: string, name: string): string {
  const d = dir.trim();
  if (!d) return "";
  return d.replace(/[\\/]+$/, "") + sepOf(d) + name.trim();
}

export function parentOf(path: string): string {
  const p = path.trim().replace(/[\\/]+$/, "");
  const i = Math.max(p.lastIndexOf("/"), p.lastIndexOf("\\"));
  if (i < 0) return p;
  const up = p.slice(0, i);
  if (!up) return "/";
  return /^[A-Za-z]:$/.test(up) ? `${up}\\` : up;
}

const lastPart = (path: string): string => path.trim().replace(/[\\/]+$/, "").split(/[\\/]/).pop() ?? "";

interface Row {
  kind: SetupKind;
  name: string;
  /** The folder it goes inside; null: inside the base folder. */
  place: string | null;
}

function pathsOf(base: string, rows: Row[]): SetupFolder[] {
  return rows.map((r) => ({ kind: r.kind, name: r.name.trim(), path: joinPath(r.place ?? base, r.name) }));
}

/** One folder's state in a few plain words (the card's second line, after the path). */
export function stateWords(c: SetupFolderCheck): { words: string; tone: "ok" | "ask" | "bad" } {
  if (c.problem) return { words: `Can't be used: ${c.problem}.`, tone: "bad" };
  if (!c.exists) return { words: "New folder", tone: "ok" };
  if (c.files === 0 && c.folders === 0) return { words: "Already there, empty", tone: "ok" };
  return { words: `Already there with ${holdsWords(c)}: you will be asked first`, tone: "ask" };
}

/** "New folder · 372 GB free": the state, then the room on its disk when it can be used. */
const withFree = (words: string, free: number | null | undefined, bad: boolean): string =>
  bad || free == null ? words : `${words} · ${sizeWords(free)} free`;

export function holdsWords(c: Pick<SetupFolderCheck, "files" | "folders" | "counted_all">): string {
  const more = c.counted_all ? "" : "at least ";
  if (c.files > 0) return `${more}${count(c.files)} file${c.files === 1 ? "" : "s"}`;
  return `${more}${count(c.folders)} folder${c.folders === 1 ? "" : "s"}`;
}

export const DATABASE_WORDS = "The catalogue of your library: dates, albums, marks and the rest, never inside a photo folder.";

/** Where the database goes when no other place is chosen: a visible folder beside the base folder, named
 * after it (~/PyPhotoOrganizer-DB beside ~/PyPhotoOrganizer; the operator's choice, 2026-12-18), so that
 * deleting, renaming or syncing the photo folder never takes the database with it. */
export const dbDefault = (base: string): string => {
  const b = base.trim().replace(/[\\/]+$/, "");
  return b ? joinPath(parentOf(b), `${lastPart(b)}-DB`) : "";
};

/** Inside the base folder (allowed, unless inside a photo folder, which the engine refuses). */
export const insideBase = (base: string, folder: string): boolean => {
  const b = base.trim().replace(/[\\/]+$/, "");
  const f = folder.trim().replace(/[\\/]+$/, "");
  return !!b && (f === b || f.startsWith(b + sepOf(b)));
};

export const INSIDE_BASE_WORDS = "If you delete, rename or sync this folder, the database goes with it.";

export function SetupScreen({ onDone, onLater }: {
  /** The four folders are made and recorded. */
  onDone: () => void;
  /** Not now: look around first. */
  onLater: () => void;
}) {
  const pick = hasFolderPicker();
  const [loaded, setLoaded] = useState(false);
  const [alreadySet, setAlreadySet] = useState(false);
  const [base, setBase] = useState("");
  const [rows, setRows] = useState<Row[]>(KINDS.map((kind) => ({ kind, name: DEFAULT_NAMES[kind], place: null })));
  const [checks, setChecks] = useState<SetupFolderCheck[] | null>(null);
  const [custom, setCustom] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [question, setQuestion] = useState<SetupFolderCheck | null>(null);
  const [db, setDb] = useState<DatabasePlace | null>(null);
  /** The folder the database goes in; null: the Database folder in the base folder. */
  const [dbFolder, setDbFolder] = useState<string | null>(null);
  const [dbCheck, setDbCheck] = useState<DatabaseCheck | null>(null);
  const [moving, setMoving] = useState<string | null>(null);
  const [movedNot, setMovedNot] = useState<string | null>(null);
  /** The last step (CC-077): "Where should your backup go?", once the folders are made. */
  const [askBackup, setAskBackup] = useState(false);
  const useAnyway = useRef<Set<SetupKind>>(new Set());
  const asked = useRef(0);

  useEffect(() => {
    let live = true;
    call("storage/get_setup", {})
      .then((s) => {
        if (!live) return;
        setAlreadySet(!s.needed);
        setBase(s.base);
        if (s.database) setDb(s.database);
        if (s.needed) setChecks(s.folders);
        setLoaded(true);
      })
      .catch((e) => {
        if (!live) return;
        setError(`The suggested folder could not be found: ${plain(e)}. Type or choose a base folder.`);
        setLoaded(true);
      });
    return () => {
      live = false;
    };
  }, []);

  const dbTarget = (b: string, f: string | null): string => f ?? dbDefault(b);

  const lookDb = useCallback(async (b: string, rs: Row[], f: string | null, place: DatabasePlace | null): Promise<DatabaseCheck | null> => {
    if (!place?.can_move || !dbTarget(b, f).trim()) {
      setDbCheck(null);
      return null;
    }
    const got = await call("storage/preview_database_place", { folder: dbTarget(b, f), photo_folders: pathsOf(b, rs).map((x) => x.path) });
    setDbCheck(got);
    return got;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const look = useCallback(async (b: string, rs: Row[]): Promise<SetupFolderCheck[] | null> => {
    const n = ++asked.current;
    try {
      const got = await call("storage/preview_setup", { folders: pathsOf(b, rs) });
      if (n === asked.current) setChecks(got);
      return got;
    } catch (e) {
      if (n === asked.current) setError(`The folders could not be checked: ${plain(e)}.`);
      return null;
    }
  }, []);

  // look again a moment after each change
  const first = useRef(true);
  useEffect(() => {
    if (!loaded || alreadySet) return;
    if (first.current) {
      first.current = false;
      if (checks) return;                       // get_setup checked the defaults already
    }
    const t = setTimeout(() => void look(base, rows), 300);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [base, rows, loaded, alreadySet, look]);

  useEffect(() => {
    if (!loaded || alreadySet) return;
    const t = setTimeout(() => void lookDb(base, rows, dbFolder, db).catch(() => setDbCheck(null)), 300);
    return () => clearTimeout(t);
  }, [base, rows, dbFolder, db, loaded, alreadySet, lookDb]);

  const chooseDbPlace = async () => {
    if (!pick) return;
    try {
      const folder = await chooseFolderPath({ lead: "The database will be kept in this folder:", title: "Choose the folder for the database: not inside a photo folder", defaultPath: dbFolder ?? base });
      if (folder) {
        setError(null);
        setDbFolder(folder);
      }
    } catch (e) {
      setError(`The folder picker did not open: ${plain(e)}.`);
    }
  };

  const change = (kind: SetupKind, patch: Partial<Row>) => {
    useAnyway.current.delete(kind);
    setError(null);
    setRows((rs) => rs.map((r) => (r.kind === kind ? { ...r, ...patch } : r)));
  };

  const chooseBase = async () => {
    if (!pick) {
      setError("Type the full path of the base folder in the box, such as /home/you/Pictures/PyPhotoOrganizer or D:\\Photos.");
      return;
    }
    try {
      const folder = await chooseFolderPath({
        lead: "Your four folders (photos, videos, earlier versions, deleted photos) will be made inside this folder:",
        title: "Choose the base folder: the four folders are made inside it",
        defaultPath: base || undefined,
      });
      if (folder) {
        useAnyway.current.clear();
        setError(null);
        setBase(folder);
      }
    } catch (e) {
      setError(`The folder picker did not open: ${plain(e)}.`);
    }
  };

  const choosePlace = async (r: Row) => {
    if (!pick) return;
    try {
      // picking the folder itself (an existing VideoVault) means it goes there, not inside it: never two levels
      const isIt = (f: string) => lastPart(f).toLowerCase() === r.name.trim().toLowerCase();
      const chosen = await chooseFolder({
        lead: `${r.name} will be this folder:`,
        title: `Choose where ${r.name} goes: it is made inside the folder you choose`,
        defaultPath: r.place ?? base,
        // the exact folder used or made, shown before anything is made (CC-078)
        check: async (f) => ({ final: isIt(f) ? f : joinPath(f, r.name) }),
      });
      if (!chosen) return;
      change(r.kind, { place: isIt(chosen.folder) ? parentOf(chosen.folder) : chosen.folder });
    } catch (e) {
      setError(`The folder picker did not open: ${plain(e)}.`);
    }
  };

  const start = async () => {
    if (busy) return;
    if (!base.trim() && rows.some((r) => r.place === null)) {
      setError("Choose a base folder first, or type its full path.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const now = await look(base, rows);
      if (!now) return;
      const bad = now.filter((c) => c.problem);
      if (bad.length) {
        setCustom(true);
        setError(bad.map((c) => `${c.name || DEFAULT_NAMES[c.kind]}: ${c.problem}.`).join(" "));
        return;
      }
      const dbNow = await lookDb(base, rows, dbFolder, db);
      if (dbNow?.problem) {
        setCustom(true);
        setError(`Database: ${dbNow.problem}.`);
        return;
      }
      const full = now.find((c) => c.exists && (c.files > 0 || c.folders > 0) && !useAnyway.current.has(c.kind));
      if (full) {
        setQuestion(full);
        return;
      }
      await call("storage/set_up_folders", { folders: pathsOf(base, rows), use_anyway: [...useAnyway.current] });
      if (dbNow && !dbNow.same) {
        try {
          const moved = await call("storage/set_database_place", { folder: dbNow.folder });
          if (moved.restarting) {
            setMoving(moved.path);
            return;
          }
        } catch (e) {
          setMovedNot(`Your folders are set up, but the database could not be moved: ${plain(e)}. It stays at ${db?.path ?? "its place"}; you can move it later in Settings, Archive and disks.`);
          return;
        }
      }
      setAskBackup(true);
    } catch (e) {
      if (e instanceof ApiCallError && e.code === "PRECONDITION_FAILED" && e.details.needs === "confirm") {
        const c = (checks ?? []).find((x) => x.kind === e.details.kind);
        if (c) {
          setQuestion({ ...c, files: Number(e.details.files ?? c.files), folders: Number(e.details.folders ?? c.folders) });
          return;
        }
      }
      setError(`Nothing was set up: ${sentence(plain(e))}.`);
    } finally {
      setBusy(false);
    }
  };

  const answer = (use: boolean) => {
    const q = question;
    setQuestion(null);
    if (!q) return;
    if (use) {
      useAnyway.current.add(q.kind);
      void start();
    } else {
      setCustom(true);
      const r = rows.find((x) => x.kind === q.kind);
      if (r && pick) void choosePlace(r);
      else setError(`Choose another place for ${q.name}, or give it another name, below.`);
    }
  };

  if (moving) {
    return (
      <main className="setup" aria-label="Set up your folders">
        <section className="setup-card" role="status">
          <h1>Your folders are ready</h1>
          <p className="setup-lead">PyPhotoOrganizer now closes and opens again to move the database to:</p>
          <p className="setup-path">{moving}</p>
          <p>This takes a moment. Nothing needs doing.</p>
        </section>
      </main>
    );
  }

  if (askBackup) {
    return (
      <main className="setup" aria-label="Set up your folders">
        <section className="setup-card">
          <h1>{WHERE_TITLE}</h1>
          <p className="setup-lead">Your folders are ready. One last step.</p>
          <BackupWhereChooser
            onChosen={onDone}
            onLater={() => {
              void call("backup/set_backup_later", {}).catch(() => undefined);
              onDone();
            }}
            laterNote="A reminder stays in the main window until you choose."
          />
          <p className="muted">The first backup starts by itself after your first import.</p>
        </section>
      </main>
    );
  }

  if (movedNot) {
    return (
      <main className="setup" aria-label="Set up your folders">
        <section className="setup-card">
          <h1>Your folders are ready</h1>
          <p className="setup-error" role="alert">
            {movedNot}
          </p>
          <div className="setup-actions">
            <button className="btn primary setup-go" onClick={onDone}>
              Go on to the photos
            </button>
          </div>
        </section>
      </main>
    );
  }

  if (alreadySet) {
    return (
      <main className="setup" aria-label="Set up your folders">
        <section className="setup-card">
          <h1>Your folders are set up</h1>
          <p>This library already has its folders. To change where one is, open Settings, Archive and disks.</p>
          <div className="setup-actions">
            <button className="btn primary setup-go" onClick={onLater}>
              Back to photos
            </button>
          </div>
        </section>
      </main>
    );
  }

  const byKind = new Map((checks ?? []).map((c) => [c.kind, c]));
  const folders = pathsOf(base, rows);
  return (
    <main className="setup" aria-label="Set up your folders">
      <section className="setup-card">
        <h1>Welcome to PyPhotoOrganizer</h1>
        <p className="setup-lead">
          First, where should your photos be kept? Pick one folder. Four folders are made inside it. If the suggestion suits you, just press{" "}
          <strong>Set up and start</strong>.
        </p>

        <label className="setup-label" htmlFor="setup-base">
          Base folder
        </label>
        <div className="setup-base">
          <input
            id="setup-base"
            className="input setup-input"
            aria-label="Base folder"
            placeholder={loaded ? "The full path, such as /home/you/Pictures/PyPhotoOrganizer or D:\\Photos" : "Finding a good place…"}
            value={base}
            onChange={(e) => {
              useAnyway.current.clear();
              setError(null);
              setBase(e.target.value);
            }}
          />
          <button className="btn setup-btn" onClick={() => void chooseBase()}>
            <FolderOpen size={18} aria-hidden="true" /> Choose…
          </button>
        </div>

        <ul className="setup-folders" aria-label="The four folders">
          {rows.map((r, i) => {
            const c = byKind.get(r.kind);
            const st = c ? stateWords(c) : null;
            const { Icon, what, label } = FOLDER_WORDS[r.kind];
            return (
              <li key={r.kind} className={`setup-folder${st ? ` ${st.tone}` : ""}`} aria-label={`${r.name || DEFAULT_NAMES[r.kind]}: ${label}`}>
                <Icon size={24} aria-hidden="true" className="setup-icon" />
                <div className="setup-folder-words">
                  <div className="setup-line">
                    {custom ? (
                      <input
                        className="input setup-name"
                        aria-label={`Name of the ${label} folder`}
                        value={r.name}
                        onChange={(e) => change(r.kind, { name: e.target.value })}
                      />
                    ) : (
                      <strong className="setup-name-text">{r.name}</strong>
                    )}
                    <span className="setup-what" title={what}>{what}</span>
                  </div>
                  <div className="setup-line">
                    <span className="setup-path mono" title={folders[i].path}>
                      {folders[i].path || "Choose a base folder first"}
                    </span>
                    {st && (
                      <span className={`setup-state ${st.tone}`} role={st.tone === "bad" ? "alert" : undefined}>
                        {withFree(st.words, c?.free_bytes, st.tone === "bad")}
                      </span>
                    )}
                  </div>
                  {custom && (
                    <div className="setup-place">
                      {pick ? (
                        <button className="btn" onClick={() => void choosePlace(r)}>
                          <FolderOpen size={16} aria-hidden="true" /> Put it somewhere else…
                        </button>
                      ) : (
                        <input
                          className="input setup-input"
                          aria-label={`Where the ${label} folder goes`}
                          placeholder="Inside the base folder; or type another folder's full path"
                          value={r.place ?? ""}
                          onChange={(e) => change(r.kind, { place: e.target.value.trim() ? e.target.value : null })}
                        />
                      )}
                      {r.place !== null && (
                        <button className="link" onClick={() => change(r.kind, { place: null })}>
                          Back inside the base folder
                        </button>
                      )}
                    </div>
                  )}
                </div>
              </li>
            );
          })}
          {db && <DatabaseRow
            db={db}
            folder={dbTarget(base, dbFolder)}
            inBase={insideBase(base, dbTarget(base, dbFolder))}
            check={dbCheck}
            custom={custom}
            moved={dbFolder !== null}
            pick={!!pick}
            onPick={() => void chooseDbPlace()}
            onType={(v) => {
              setError(null);
              setDbFolder(v.trim() ? v : null);
            }}
            onBack={() => setDbFolder(null)}
          />}
        </ul>

        <footer className="setup-footer">
          {error && (
            <p className="setup-error" role="alert">
              {error}
            </p>
          )}
          <div className="setup-actions">
            <button className="btn primary setup-go" onClick={() => void start()}>
              {busy ? "Setting up…" : "Set up and start"}
            </button>
            <button className="btn setup-btn" aria-expanded={custom} onClick={() => setCustom((v) => !v)}>
              {custom ? "Done changing" : "Change names or places"}
            </button>
            <button className="link setup-later" onClick={onLater}>
              Not now: look around first (nothing can be imported until this is done)
            </button>
          </div>
        </footer>
      </section>

      {question && (
        <div className="setup-ask-back" role="presentation">
          <section className="setup-ask" role="alertdialog" aria-modal="true" aria-label="This folder is not empty">
            <h2>
              {question.name} already has {holdsWords(question)} in it
            </h2>
            <p className="mono setup-path">{question.path}</p>
            <p>
              Photos would be filed in among what is there now. Nothing there is moved or deleted. Use it anyway, or choose another place?
            </p>
            <div className="setup-actions">
              <button className="btn primary setup-go" onClick={() => answer(true)}>
                Use it anyway
              </button>
              <button className="btn setup-btn" onClick={() => answer(false)}>
                Choose another
              </button>
            </div>
          </section>
        </div>
      )}
    </main>
  );
}

function DatabaseRow({ db, folder, inBase, check, custom, moved, pick, onPick, onType, onBack }: {
  db: DatabasePlace;
  folder: string;
  /** The chosen place is inside the base folder: allowed, with a warning. */
  inBase: boolean;
  check: DatabaseCheck | null;
  custom: boolean;
  moved: boolean;
  pick: boolean;
  onPick: () => void;
  onType: (v: string) => void;
  onBack: () => void;
}) {
  const warn = db.can_move && !check?.problem && !check?.same && inBase;
  const tone = !db.can_move ? "ok" : check?.problem ? "bad" : warn ? "ask" : "ok";
  return (
    <li className={`setup-folder ${tone}`} aria-label="Database (kept apart from the photos): the library's catalogue">
      <Database size={24} aria-hidden="true" className="setup-icon" />
      <div className="setup-folder-words">
        <div className="setup-line">
          <strong className="setup-name-text">Database <span className="setup-name-note">(kept apart from the photos)</span></strong>
          <span className="setup-what" title={DATABASE_WORDS}>{DATABASE_WORDS}</span>
        </div>
        {db.can_move ? (
          <>
            <div className="setup-line">
              <span className="setup-path" title={check?.path}>{check?.path ?? folder}</span>
              {check && (
                <span className={`setup-state ${tone}`} role={check.problem ? "alert" : undefined}
                  title={check.problem || check.same ? undefined : "The app closes and opens again to move it"}>
                  {check.problem
                    ? `Can't be used: ${check.problem}.`
                    : check.same
                      ? "It is here already"
                      : withFree("It moves here when you press Set up and start", check.free_bytes, false)}
                </span>
              )}
            </div>
            {warn && (
              <span className="setup-state ask" role="note">
                Inside the base folder. {INSIDE_BASE_WORDS}
              </span>
            )}
            {custom && (
              <div className="setup-place">
                {pick ? (
                  <button className="btn" onClick={onPick}>
                    <FolderOpen size={16} aria-hidden="true" /> Put it somewhere else…
                  </button>
                ) : (
                  <input
                    className="input setup-input"
                    aria-label="Folder for the database"
                    placeholder="Beside the base folder (its name with -DB); or type another folder's full path"
                    value={moved ? folder : ""}
                    onChange={(e) => onType(e.target.value)}
                  />
                )}
                {moved && (
                  <button className="link" onClick={onBack}>
                    Back to the folder beside the base folder
                  </button>
                )}
              </div>
            )}
          </>
        ) : (
          <div className="setup-line">
            <span className="setup-path">{db.path}</span>
            <span className="setup-state ok">It stays where it is: {db.why_not}.</span>
          </div>
        )}
      </div>
    </li>
  );
}
