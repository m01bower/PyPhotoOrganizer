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
import { exportUndo } from "../albums/albumUndo";
import { useLibraryVersion } from "../state/changes";
import { AlertTriangle, Folder, RefreshCw, Upload } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { ApiCallError, call } from "../api/client";
import type { AlbumExport, AlbumExportChange, AlbumNode, AllPhotos, CopyNamePreview, ExportPlan, GoogleAccount, JobStatus, LeftAlone, TargetType } from "../api/types";
import { sizeWords } from "../import/words";
import { Modal } from "../components/Dialogs";
import { jobFailures, waitForJob } from "../import/engine";
import { chooseFolderPath, hasFolderPicker } from "../components/FolderChooser";
import { useNotices } from "../state/notices";
import "./albumexport.css";
import { BackToPhotos } from "../components/BackToPhotos";
import { CloseButton } from "../components/CloseButton";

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

/** A smart album with no rules holds every photo (D-47, CC-042): said plainly before it is exported. */
export function noRulesWords(n: AllPhotos): string {
  return `This smart album has no rules, so it holds all ${n.photos.toLocaleString()} ${n.photos === 1 ? "photo" : "photos"} (${sizeWords(n.bytes)}). Add a rule first if you only want some.`;
}

/** The no-rules warning: a warning only, the export still goes ahead. */
export function NoRulesWarning({ noRules }: { noRules: AllPhotos | null | undefined }) {
  if (!noRules) return null;
  return (
    <p className="ae-norules" role="note">
      <AlertTriangle size={14} aria-hidden="true" /> <span>{noRulesWords(noRules)}</span>
    </p>
  );
}

/** The two Refresh modes, set by the stored sync_deletions setting (CC-025). */
export const MIRROR_WORDS = {
  label: "Keep the folder exactly like the album",
  on: "On: Refresh puts back missing or damaged copies and removes photos that left the album and files this album didn't make. You see every file first.",
  off: "Off: Refresh only sends copies. Files already in the folder are left as they are.",
};
/** Turn photos upright for old photo frames (CC-080): off unless ticked; Refresh redraws the copies it changes. */
export const UPRIGHT_WORDS = {
  label: "Turn photos upright for old photo frames",
  note: "Some older frames show a photo on its side when the camera only noted which way up it was held. Ticked, those photos are turned in the copy itself; the next Refresh replaces their copies. Your archive is not changed.",
};
export const COPIES_ONLY = "Copies only: files already in the folder are left as they are.";
const WHY_LEFT: Record<LeftAlone["why"], string> = { system: "made by the computer", link: "a link, not followed", other_album: "another album's copy" };

/** The Refresh preview's count lines, in plain words ("2 new", "1 missing, put back"...). */
export function refreshLines(p: ExportPlan, target: TargetType | null): string[] {
  const lines = [`${p.add} new`, `${p.replace} replaced`];
  if (!p.mirror) return lines;
  if (target !== "google_photos") lines.push(`${p.missing} missing, put back`);
  lines.push(`${p.remove} removed (left the album)`);
  if (target !== "google_photos") lines.push(`${p.extra_files.length} ${p.extra_files.length === 1 ? "file" : "files"} this album didn't make will be removed`);
  return lines;
}

/** What Refresh will do, before it does it: every file it would remove is named. Nothing happens until Refresh is pressed. */
export function RefreshPreview({ plan, target, onCancel, onConfirm }: {
  plan: ExportPlan;
  target: TargetType | null;
  onCancel: () => void;
  onConfirm: (removeFiles: string[]) => void;
}) {
  const google = target === "google_photos";
  const extras = plan.mirror && !google ? plan.extra_files : [];
  return (
    <Modal
      title="Refresh the copies"
      onClose={onCancel}
      className="ae-preview"
      foot={
        <>
          <span className="spacer" />
          <button className="btn" onClick={onCancel}>
            Cancel
          </button>
          <button className="btn primary" onClick={() => onConfirm(extras)}>
            {extras.length ? `Refresh and remove ${extras.length} ${extras.length === 1 ? "file" : "files"}` : "Refresh"}
          </button>
        </>
      }
    >
      <NoRulesWarning noRules={plan.no_rules} />
      <p className="ae-mode">
        <strong>{plan.mirror ? (google ? "Keep the Google Photos album exactly like the album." : "Keep the folder exactly like the album.") : COPIES_ONLY}</strong>
      </p>
      <ul className="ae-lines" aria-label="What Refresh will do">
        {refreshLines(plan, target).map((l) => (
          <li key={l} className={l.startsWith("0 ") ? "muted" : ""}>
            {l}
          </li>
        ))}
      </ul>
      {extras.length > 0 && (
        <ul className="ae-files" aria-label="Files that will be removed">
          {extras.map((f) => (
            <li key={f}>{f}</li>
          ))}
        </ul>
      )}
      {plan.mirror && google && (
        <p className="muted ae-small">
          Copies missing from the Google album are put back during the Refresh. Photos added to it some other way are left alone: Google Photos does not let the app remove them.
        </p>
      )}
      {plan.mirror && !google && (
        <>
          <p className="muted ae-small">
            Files the computer makes (such as .DS_Store, Thumbs.db, desktop.ini, .Trashes, System Volume Information), links and other albums' copies are left alone. Nothing outside the
            folder is touched.
          </p>
          {plan.left_alone.length > 0 && (
            <>
              <div className="ae-small">{plan.left_alone.length} left alone</div>
              <ul className="ae-files" aria-label="Files left alone">
                {plan.left_alone.map((f) => (
                  <li key={f.path}>
                    {f.path} <span className="muted">({WHY_LEFT[f.why]})</span>
                  </li>
                ))}
              </ul>
            </>
          )}
        </>
      )}
    </Modal>
  );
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

  const version = useLibraryVersion("copies", "albums");
  useEffect(() => void loadAlbums(), [loadAlbums, version]);
  useEffect(() => void loadExport(), [loadExport, version]);

  const save = async (changes: AlbumExportChange): Promise<boolean> => {
    if (picked === null) return false;
    try {
      const before = exp;
      setExp(await call("albumexport/update_album_export", { album_id: picked, changes }));
      if (before) {
        const u = exportUndo(before, changes);
        notify("Changed the album's export settings.", "done", "back" in u ? { label: "Undo", run: () => call("albumexport/update_album_export", { album_id: before.album_id, changes: u.back }) } : undefined, "final" in u ? { final: u.final } : undefined);
      }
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
      const r = (done.result ?? {}) as { added?: number; replaced?: number; removed?: number; recognised?: number; put_back?: number; extra_removed?: number };
      const problems = jobFailures(done);
      notify(
        `${what}: ${r.added ?? 0} copied, ${r.replaced ?? 0} replaced, ${r.removed ?? 0} removed` +
          (r.recognised ? `, ${r.recognised} already there` : "") +
          (r.put_back ? `, ${r.put_back} put back` : "") +
          (r.extra_removed ? `, ${r.extra_removed} other files removed` : "") +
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

  const go = async (removeFiles: string[] = []) => {
    if (!run || picked === null) return;
    const { kind } = run;
    setRun(null);
    try {
      const id =
        kind === "refresh"
          ? await call("albumexport/start_refresh_export", { album_id: picked, ...(removeFiles.length ? { remove_files: removeFiles } : {}) })
          : await call("albumexport/start_rebuild_export", { album_id: picked });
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
    const pick = hasFolderPicker();
    if (!pick) return setTyping(true);
    try {
      const folder = await chooseFolderPath({ lead: "The copies will go into this folder:", title: target === "meural" ? "Choose the Meural card" : "Choose where the copies go" });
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
        <CloseButton onClose={onClose} />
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
            {a.export_enabled && (
              <span title={`Exports to ${a.target_type ? TARGET_WORDS[a.target_type] : "nowhere yet"}`}>
                <Upload size={13} aria-label="Exported" />
              </span>
            )}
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
                    <RefreshCw size={14} aria-hidden="true" /> Refresh
                  </button>
                  <button className="btn" onClick={() => void ask("rebuild")}>
                    Rebuild
                  </button>
                </div>
                <p className="muted ae-small">
                  {exp.sync_deletions
                    ? "Refresh keeps the folder exactly like the album: it shows every file it would remove first."
                    : "Refresh only sends copies: files already in the folder are left as they are."}{" "}
                  Rebuild deletes the album's own copies and makes them again.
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
      {run?.kind === "refresh" && <RefreshPreview plan={run.plan} target={exp?.target_type ?? null} onCancel={() => setRun(null)} onConfirm={(files) => void go(files)} />}
      {run?.kind === "rebuild" && (
        <Modal
          title="Rebuild the copies"
          onClose={() => setRun(null)}
          foot={
            <>
              <span className="spacer" />
              <button className="btn" onClick={() => setRun(null)}>
                Cancel
              </button>
              <button className="btn primary" onClick={() => void go()}>
                Rebuild
              </button>
            </>
          }
        >
          <NoRulesWarning noRules={run.plan.no_rules} />
          <p>Rebuild will {planWords(run.plan)}.</p>
          <p className="muted">Only the files this album made are deleted; anything else in the folder stays.</p>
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
        <h3 className="ae-h">
          <Upload size={14} aria-hidden="true" /> Export
        </h3>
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
      <NoRulesWarning noRules={exp.no_rules} />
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
            <span className="ae-row">
              <Folder size={14} aria-hidden="true" /> {exp.target_name ?? "no folder chosen"}
            </span>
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
        <span className="ae-label">Other files</span>
        <span className="ae-col">
          <label>
            <input type="checkbox" checked={exp.sync_deletions} onChange={(e) => void onSave({ sync_deletions: e.target.checked })} /> {MIRROR_WORDS.label}
          </label>
          <span className={`ae-small${exp.sync_deletions ? "" : " muted"}`}>{MIRROR_WORDS.on}</span>
          <span className={`ae-small${exp.sync_deletions ? " muted" : ""}`}>{MIRROR_WORDS.off}</span>
        </span>
        <span className="ae-label">Sideways photos</span>
        <span className="ae-col">
          <label>
            <input type="checkbox" checked={!!exp.upright} onChange={(e) => void onSave({ upright: e.target.checked })} /> {UPRIGHT_WORDS.label}
          </label>
          <span className="ae-small muted">{UPRIGHT_WORDS.note}</span>
        </span>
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
