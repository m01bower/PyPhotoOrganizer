/**
 * Export to a photo frame (Spec 7, Album tree editor: Export to a photo frame; board AlbumExport).
 * Albums on the left (those exporting first), the chosen album's export settings in the middle
 * (target, where, names, shape), and on the right what is chosen: "2 new, 1 changed since the last
 * Refresh", Refresh and Rebuild (each previewed first), the running job, and the Google account.
 * Refresh all exports sits at the top. Copies change only when Refresh or Rebuild is pressed.
 *
 * Until the album tree editor is built, settings changed here are saved at once (update_album_export).
 * Controls are never greyed out: one that cannot act says why.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { ApiCallError, call } from "../api/client";
import type { AlbumExport, AlbumExportChange, AlbumNode, CopyNamePreview, ExportPlan, GoogleAccount, JobStatus } from "../api/types";
import { Modal } from "../components/Dialogs";
import { desktopFolderPicker, jobFailures, waitForJob } from "../import/engine";
import { useNotices } from "../state/notices";
import "./albumexport.css";
import { BackToPhotos } from "../components/BackToPhotos";

export const NUMBERED_TEMPLATE = "{order:04d}_{original_name}";
const TARGET_WORDS = { folder: "Folder", meural: "Meural card", google_photos: "Google Photos album" } as const;
type Target = keyof typeof TARGET_WORDS;
type Run = { kind: "refresh" | "rebuild"; plan: ExportPlan };

/** "2 new, 1 changed" (nothing to do: "up to date"). */
export function sinceWords(e: AlbumExport): string {
  const parts = [e.new && `${e.new} new`, e.changed && `${e.changed} changed`, e.gone && `${e.gone} gone`].filter(Boolean);
  return parts.length ? parts.join(", ") : "up to date";
}

/** "copy 2, replace 1, remove 4" for a Refresh or Rebuild preview. */
export function planWords(p: ExportPlan): string {
  const parts = [p.add && `copy ${p.add}`, p.replace && `replace ${p.replace}`, p.remove && `remove ${p.remove}`].filter(Boolean);
  return parts.length ? parts.join(", ") : "change nothing";
}

function day(iso: string | null): string {
  if (!iso) return "never";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}

/** Every album, depth first, in the operator's order. */
async function allAlbums(parent: number | null = null, depth = 0): Promise<(AlbumNode & { depth: number })[]> {
  const page = await call("albums/list_albums", { parent_id: parent, page_size: 1000 });
  const out: (AlbumNode & { depth: number })[] = [];
  for (const a of page.items) {
    out.push({ ...a, depth });
    if (a.has_children) out.push(...(await allAlbums(a.album_id, depth + 1)));
  }
  return out;
}

export function ExportWindow({ albumId, onClose }: { albumId?: number; onClose: () => void }) {
  const { notify, fail } = useNotices();
  const [albums, setAlbums] = useState<(AlbumNode & { depth: number })[]>([]);
  const [picked, setPicked] = useState<number | null>(albumId ?? null);
  const [exp, setExp] = useState<AlbumExport | null>(null);
  const [run, setRun] = useState<Run | null>(null);
  const [job, setJob] = useState<JobStatus | null>(null);
  const [typing, setTyping] = useState(false);

  const loadAlbums = useCallback(async () => {
    try {
      const list = await allAlbums();
      setAlbums(list);
      setPicked((p) => p ?? list.find((a) => a.export_enabled)?.album_id ?? list[0]?.album_id ?? null);
    } catch (e) {
      fail(e, "Loading the albums");
    }
  }, [fail]);

  const loadExport = useCallback(async () => {
    if (picked === null) return;
    try {
      setExp(await call("albumexport/get_album_export", { album_id: picked }));
    } catch (e) {
      fail(e, "Loading the export settings");
    }
  }, [picked, fail]);

  useEffect(() => void loadAlbums(), [loadAlbums]);
  useEffect(() => void loadExport(), [loadExport]);

  const save = async (changes: AlbumExportChange): Promise<boolean> => {
    if (picked === null) return false;
    try {
      setExp(await call("albumexport/update_album_export", { album_id: picked, changes }));
      if ("enabled" in changes || "target_type" in changes) void loadAlbums();
      return true;
    } catch (e) {
      fail(e, "Saving the export settings");
      return false;
    }
  };

  const follow = async (jobId: number, what: string) => {
    try {
      const done = await waitForJob(jobId, 500, setJob);
      const r = (done.result ?? {}) as { added?: number; replaced?: number; removed?: number; recognised?: number };
      const problems = jobFailures(done);
      notify(
        `${what}: ${r.added ?? 0} copied, ${r.replaced ?? 0} replaced, ${r.removed ?? 0} removed` +
          (r.recognised ? `, ${r.recognised} already there` : "") +
          (problems.length ? `; ${problems.length} could not be done` : ""),
        problems.length || done.state !== "succeeded" ? "warn" : "done",
      );
    } catch (e) {
      fail(e, what);
    }
    void loadExport();
    void loadAlbums();
  };

  const ask = async (kind: Run["kind"]) => {
    if (picked === null) return notify("Choose an album on the left first.");
    try {
      const plan = await call(kind === "refresh" ? "albumexport/preview_refresh_export" : "albumexport/preview_rebuild_export", { album_id: picked });
      setRun({ kind, plan });
    } catch (e) {
      fail(e, kind === "refresh" ? "Refresh" : "Rebuild");
    }
  };

  const go = async () => {
    if (!run || picked === null) return;
    const { kind } = run;
    setRun(null);
    try {
      const id = await call(kind === "refresh" ? "albumexport/start_refresh_export" : "albumexport/start_rebuild_export", { album_id: picked });
      void follow(id, kind === "refresh" ? "Refresh" : "Rebuild");
    } catch (e) {
      fail(e, kind === "refresh" ? "Refresh" : "Rebuild");
    }
  };

  const refreshAll = async () => {
    try {
      void follow(await call("albumexport/start_refresh_all_exports", {}), "Refresh all exports");
    } catch (e) {
      fail(e, "Refresh all exports");
    }
  };

  const chooseFolder = async (target: Target) => {
    const pick = desktopFolderPicker();
    if (!pick) return setTyping(true);
    try {
      const folder = await pick({ title: target === "meural" ? "Choose the Meural card" : "Choose where the copies go" });
      if (folder) await save({ target_type: target, folder, enabled: true });
    } catch (e) {
      fail(e, "Choosing a folder");
    }
  };

  const setTarget = async (target: Target) => {
    if (!exp) return;
    if (target === "google_photos") return void save({ target_type: target, enabled: true });
    if (exp.target_type === "folder" || exp.target_type === "meural") return void save({ target_type: target, enabled: true });
    await chooseFolder(target);
  };

  const album = albums.find((a) => a.album_id === picked);
  const running = job && !["succeeded", "failed", "cancelled", "interrupted", "paused"].includes(job.state);

  return (
    <div className="ae-window" role="dialog" aria-label="Export to a photo frame">
      <div className="ae-top">
        <BackToPhotos onBack={onClose} label={albumId === undefined ? "Back to photos" : "Back to albums"} esc />
        <strong>Export to a photo frame</strong>
        <span className="muted">Copies change only when you press Refresh or Rebuild.</span>
        <span className="spacer" />
        <button className="btn" onClick={() => void refreshAll()}>
          Refresh all exports
        </button>
        <button className="btn ghost" aria-label="Close" onClick={onClose}>
          ×
        </button>
      </div>
      <nav className="ae-albums" aria-label="Albums">
        {albums.length === 0 && <p className="muted ae-pad">No albums yet. Make one in the album editor first.</p>}
        {albums.map((a) => (
          <button
            key={a.album_id}
            className={`ae-album${a.album_id === picked ? " on" : ""}`}
            style={{ paddingLeft: 12 + a.depth * 14 }}
            onClick={() => setPicked(a.album_id)}
          >
            <span className="ae-album-name">{a.name}</span>
            {a.export_enabled && <span title={`Exports to ${a.target_type ? TARGET_WORDS[a.target_type] : "nowhere yet"}`}>⇪</span>}
          </button>
        ))}
      </nav>
      <main className="ae-main">
        {!exp || !album ? (
          <p className="muted">Choose an album on the left.</p>
        ) : (
          <Settings key={exp.album_id} album={album} exp={exp} onSave={save} onChooseFolder={chooseFolder} onTarget={setTarget} />
        )}
      </main>
      <aside className="ae-right" aria-label="Export status">
        {exp && album && (
          <>
            <h3 className="ae-h">{album.name}</h3>
            {exp.enabled ? (
              <div className="ae-status">
                <div>
                  Since the last Refresh ({day(exp.last_refresh)}): <strong>{sinceWords(exp)}</strong>
                </div>
                <div className="muted">
                  {exp.exported_count} copies made · to {exp.target_name ?? "no place yet"}
                  {exp.last_rebuild ? ` · rebuilt ${day(exp.last_rebuild)}` : ""}
                </div>
                <div className="ae-row">
                  <button className="btn primary" onClick={() => void ask("refresh")}>
                    ⟳ Refresh
                  </button>
                  <button className="btn" onClick={() => void ask("rebuild")}>
                    Rebuild
                  </button>
                </div>
                <p className="muted ae-small">
                  Refresh copies in new photos, replaces revised ones and, with sync deletions, removes those that left. Rebuild deletes the
                  album's own copies and makes them again; nothing else in the folder is touched.
                </p>
              </div>
            ) : (
              <p className="muted">This album is not exported. Choose a target in the middle to start.</p>
            )}
            {running && job && (
              <div className="ae-status" aria-live="polite">
                Working… {job.progress_done} done{job.message ? ` (${job.message})` : ""}
              </div>
            )}
            {job && !running && jobFailures(job).length > 0 && (
              <div className="ae-status">
                <strong>Not done</strong>
                <ul className="ae-fails">
                  {jobFailures(job).slice(0, 8).map((f, i) => (
                    <li key={i}>{f}</li>
                  ))}
                </ul>
              </div>
            )}
            {exp.target_type === "google_photos" && <GoogleBox />}
          </>
        )}
      </aside>
      {run && (
        <Modal
          title={run.kind === "refresh" ? "Refresh the copies" : "Rebuild the copies"}
          onClose={() => setRun(null)}
          foot={
            <>
              <span className="spacer" />
              <button className="btn" onClick={() => setRun(null)}>
                Cancel
              </button>
              <button className="btn primary" onClick={() => void go()}>
                {run.kind === "refresh" ? "Refresh" : "Rebuild"}
              </button>
            </>
          }
        >
          <p>
            {run.kind === "refresh" ? "Refresh" : "Rebuild"} will {planWords(run.plan)}.
          </p>
          {run.kind === "rebuild" && <p className="muted">Only the files this album made are deleted; anything else in the folder stays.</p>}
        </Modal>
      )}
      {typing && (
        <TypeFolder
          onClose={() => setTyping(false)}
          onUse={async (folder, target) => {
            if (await save({ target_type: target, folder, enabled: true })) setTyping(false);
          }}
          target={exp?.target_type === "meural" ? "meural" : "folder"}
        />
      )}
    </div>
  );
}

function Settings({ album, exp, onSave, onChooseFolder, onTarget }: {
  album: AlbumNode;
  exp: AlbumExport;
  onSave: (c: AlbumExportChange) => Promise<boolean>;
  onChooseFolder: (t: Target) => Promise<void>;
  onTarget: (t: Target) => Promise<void>;
}) {
  const [template, setTemplate] = useState(exp.copy_name_template ?? "");
  const [title, setTitle] = useState(exp.target_type === "google_photos" ? (exp.target_name ?? "") : album.name);
  const [preview, setPreview] = useState<CopyNamePreview | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const timer = useRef<number | undefined>(undefined);
  const [editing, setEditing] = useState(false);
  const saved = exp.copy_name_mode === "archive" ? "archive" : exp.copy_name_template === NUMBERED_TEMPLATE ? "numbered" : "own";
  const nameMode = editing ? "own" : saved;
  const shown = nameMode === "own" ? template : nameMode === "numbered" ? NUMBERED_TEMPLATE : null;

  useEffect(() => {
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => {
      const mode = shown === null ? "archive" : "template";
      call("albumexport/preview_copy_names", { album_id: exp.album_id, mode, template: shown })
        .then((p) => {
          setPreview(p);
          setPreviewError(null);
        })
        .catch((e) => setPreviewError(e instanceof ApiCallError ? e.plain : String(e)));
    }, 250);
    return () => window.clearTimeout(timer.current);
  }, [exp.album_id, shown]);

  const target = exp.target_type;
  return (
    <div className="ae-settings">
      <div className="ae-row">
        <h3 className="ae-h">⇪ Export</h3>
        <span className="spacer" />
        {exp.enabled ? (
          <button className="link" onClick={() => void onSave({ enabled: false })}>
            Stop exporting
          </button>
        ) : (
          target && (
            <button className="link" onClick={() => void onSave({ enabled: true })}>
              Export again
            </button>
          )
        )}
      </div>
      <div className="seg ae-targets" role="radiogroup" aria-label="Target">
        {(Object.keys(TARGET_WORDS) as Target[]).map((t) => (
          <button key={t} role="radio" aria-checked={target === t} className={target === t ? "on" : ""} onClick={() => void onTarget(t)}>
            {TARGET_WORDS[t]}
          </button>
        ))}
      </div>
      <div className="ae-grid">
        <span className="ae-label">Where</span>
        {target === "google_photos" ? (
          <span className="ae-row">
            <input className="input" aria-label="Google Photos album title" value={title} onChange={(e) => setTitle(e.target.value)} />
            <button className="btn" onClick={() => void onSave({ google_album_title: title })}>
              Use this title
            </button>
          </span>
        ) : (
          <span className="ae-row">
            <span>🗀 {exp.target_name ?? "no folder chosen"}</span>
            <button className="btn" onClick={() => void onChooseFolder(target === "meural" ? "meural" : "folder")}>
              Choose folder…
            </button>
          </span>
        )}
        <span className="ae-label">Names</span>
        <span className="ae-col">
          <span className="ae-row">
            <label>
              <input type="radio" name="names" checked={nameMode === "archive"} onChange={() => void onSave({ copy_name_mode: "archive" }).then(() => setEditing(false))} /> Archive names
            </label>
            <label>
              <input
                type="radio"
                name="names"
                checked={nameMode === "numbered"}
                onChange={() => void onSave({ copy_name_mode: "template", copy_name_template: NUMBERED_TEMPLATE }).then(() => setEditing(false))}
              />{" "}
              Numbered in order
            </label>
            <label>
              <input
                type="radio"
                name="names"
                checked={nameMode === "own"}
                onChange={() => {
                  setEditing(true);
                  setTemplate(template || "{year}-{month} {order:03d}");
                }}
              />{" "}
              Own template
            </label>
          </span>
          {nameMode === "own" && (
            <span className="ae-row">
              <input className="input wide" aria-label="Copy name template" value={template} onChange={(e) => setTemplate(e.target.value)} />
              <button
                className="btn"
                onClick={() => void onSave({ copy_name_mode: "template", copy_name_template: template }).then((ok) => ok && setEditing(false))}
              >
                Use template
              </button>
            </span>
          )}
          <span className="muted ae-small">
            {previewError ??
              (preview?.sample.length
                ? `${preview.sample
                    .slice(0, 3)
                    .map((s) => s.copy_name)
                    .join(", ")}${preview.clashes ? ` (${preview.clashes} told apart with _1, _2)` : ""}, in the album's order`
                : "No photos to name yet")}
          </span>
          <span className="muted ae-small">A name change reaches copies already made at the next Rebuild.</span>
        </span>
        <span className="ae-label">Shape</span>
        <span className="ae-col">
          <span className="ae-row">
            <label>
              <input type="radio" name="shape" checked={exp.shape === "one_folder"} onChange={() => void onSave({ shape: "one_folder" })} /> One folder
            </label>
            <label>
              <input type="radio" name="shape" checked={exp.shape === "tree"} onChange={() => void onSave({ shape: "tree" })} /> Keep the tree
            </label>
          </span>
          <span className="muted ae-small">
            {target === "google_photos"
              ? "Google Photos albums cannot hold albums: everything goes into one album."
              : exp.shape === "one_folder"
                ? "Everything in one folder, each photo once"
                : target === "meural"
                  ? "The album's own photos in meural1, its first sub-albums in meural2 to meural4"
                  : "Each sub-album in its own folder"}
          </span>
        </span>
        <span className="ae-label">Sync deletions</span>
        <label>
          <input type="checkbox" checked={exp.sync_deletions} onChange={(e) => void onSave({ sync_deletions: e.target.checked })} /> Refresh removes
          copies of photos that left the album
        </label>
      </div>
    </div>
  );
}

function TypeFolder({ target, onUse, onClose }: { target: Target; onUse: (folder: string, target: Target) => Promise<void>; onClose: () => void }) {
  const { notify } = useNotices();
  const [folder, setFolder] = useState("");
  return (
    <Modal
      title="Where the copies go"
      onClose={onClose}
      foot={
        <>
          <span className="spacer" />
          <button className="btn" onClick={onClose}>
            Cancel
          </button>
          <button
            className="btn primary"
            onClick={() => (folder.trim() ? void onUse(folder.trim(), target) : notify("Type the folder's full path first, such as /media/FRAME.", "warn"))}
          >
            Use this folder
          </button>
        </>
      }
    >
      <p className="muted">Choosing with a window needs the desktop app. Type the full path of the card, stick or folder.</p>
      <input className="input wide" aria-label="Folder" value={folder} onChange={(e) => setFolder(e.target.value)} />
    </Modal>
  );
}

/** Settings › Accounts in small: whether the app is signed in to Google Photos. */
export function GoogleBox() {
  const { notify, fail } = useNotices();
  const [account, setAccount] = useState<GoogleAccount | null>(null);
  const [unavailable, setUnavailable] = useState<string | null>(null);
  const [pending, setPending] = useState<string | null>(null);
  const [code, setCode] = useState("");

  const load = useCallback(() => {
    call("albumexport/get_google_account", {})
      .then((a) => {
        setAccount(a);
        setUnavailable(null);
      })
      .catch((e) => setUnavailable(e instanceof ApiCallError && e.code === "NOT_AVAILABLE" ? "Turn on Google Photos export under Settings › Features first." : String(e)));
  }, []);
  useEffect(load, [load]);

  const signIn = async () => {
    try {
      const link = await call("albumexport/create_google_sign_in", {});
      window.open(link.auth_url, "_blank", "noopener");
      setPending(link.state);
    } catch (e) {
      fail(e, "Signing in to Google");
    }
  };
  const finish = async () => {
    if (!pending) return;
    if (!code.trim()) return notify("Paste the code from Google's page first.", "warn");
    try {
      setAccount(await call("albumexport/set_google_sign_in_code", { state: pending, code: code.trim() }));
      setPending(null);
      setCode("");
    } catch (e) {
      fail(e, "Signing in to Google");
    }
  };
  const signOut = async () => {
    try {
      setAccount(await call("albumexport/delete_google_sign_in", {}));
    } catch (e) {
      fail(e, "Signing out of Google");
    }
  };

  return (
    <div className="ae-status" aria-label="Google account">
      <strong>Google Photos</strong>
      {unavailable ? (
        <span className="muted">{unavailable}</span>
      ) : !account ? (
        <span className="muted">Asking…</span>
      ) : account.signed_in ? (
        <span className="ae-row">
          Signed in{account.email ? ` as ${account.email}` : ""}
          <span className="spacer" />
          <button className="btn" onClick={() => void signOut()}>
            Sign out
          </button>
        </span>
      ) : (
        <span className="ae-col">
          <span className={account.needs_sign_in_again ? "amber" : "muted"}>
            {account.needs_sign_in_again ? "The sign-in has expired or was revoked. Sign in again." : "Not signed in. Refresh needs a sign-in."}
          </span>
          <button className="btn" onClick={() => void signIn()}>
            Sign in with Google…
          </button>
        </span>
      )}
      {pending && (
        <span className="ae-col">
          <span className="muted ae-small">Google's page opened in your browser. When it hands back a code, paste it here.</span>
          <span className="ae-row">
            <input className="input" aria-label="Code from Google" value={code} onChange={(e) => setCode(e.target.value)} />
            <button className="btn primary" onClick={() => void finish()}>
              Finish signing in
            </button>
          </span>
        </span>
      )}
    </div>
  );
}
