/**
 * Export, inside the album's settings (board AlbumExport; Spec 7, Export to a photo frame): Off
 * with "Set up export…", or the target (Folder, Meural card, Google Photos album), where the copies
 * go, their names and shape, "Since the last Refresh (2 Dec 2026): 2 new, 1 changed" and Refresh and
 * Rebuild, and "Keep the folder exactly like the album" (CC-025). Export settings save at once;
 * Refresh shows its preview first (RefreshPreview: every file it would remove is named, and only
 * those confirmed are passed as remove_files); Rebuild asks first, because it deletes the album's
 * own copies.
 */
import { exportUndo } from "./albumUndo";
import { Folder, RefreshCw, Upload } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { call } from "../api/client";
import type { AlbumExport, AlbumExportChange, CopyNamePreview, ExportPlan, JobStatus } from "../api/types";
import { GoogleBox, MIRROR_WORDS, NoRulesWarning, NUMBERED_TEMPLATE, planWords, RefreshPreview, sinceWords, UPRIGHT_WORDS } from "../albumexport/ExportWindow";
import { jobFailures, waitForJob } from "../import/engine";
import { chooseFolderPath, hasFolderPicker } from "../components/FolderChooser";
import { useLibraryVersion } from "../state/changes";
import { useNotices } from "../state/notices";

const TARGET_WORDS = { folder: "Folder", meural: "Meural card", google_photos: "Google Photos album" } as const;
type Target = keyof typeof TARGET_WORDS;

function day(iso: string | null): string {
  if (!iso) return "never";
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}

const NOTE = "Copy this album out of the archive, to a photo frame's card, a shared folder or Google Photos.";

export function ExportSection({ albumId, albumName, onChanged }: {
  /** null: the album is not written yet. */
  albumId: number | null;
  albumName: string;
  /** The export was switched on or off: the tree's export mark changes. */
  onChanged: () => void;
}) {
  const { notify, fail } = useNotices();
  const [exp, setExp] = useState<AlbumExport | null>(null);
  const [open, setOpen] = useState(false);
  const [typing, setTyping] = useState<Target | null>(null);
  const [folder, setFolder] = useState("");
  const [names, setNames] = useState<CopyNamePreview | null>(null);
  const [rebuild, setRebuild] = useState<ExportPlan | null>(null);
  /** Refresh's preview (CC-025): nothing is copied or removed until it is confirmed. */
  const [preview, setPreview] = useState<ExportPlan | null>(null);
  const [job, setJob] = useState<JobStatus | null>(null);

  const load = useCallback(async () => {
    if (albumId === null) return setExp(null);
    try {
      setExp(await call("albumexport/get_album_export", { album_id: albumId }));
    } catch (e) {
      fail(e, "Export settings");
    }
  }, [albumId, fail]);
  useEffect(() => {
    setOpen(false);
    setTyping(null);
    setRebuild(null);
    void load();
  }, [load]);
  const version = useLibraryVersion("copies"); // an export or a check that ended
  useEffect(() => {
    if (version) void load();
  }, [load, version]);

  const numbered = exp?.copy_name_mode === "template" && exp.copy_name_template === NUMBERED_TEMPLATE;
  useEffect(() => {
    let live = true;
    setNames(null);
    if (!exp || !exp.target_type) return;
    const template = exp.copy_name_mode === "template" ? exp.copy_name_template : null;
    call("albumexport/preview_copy_names", { album_id: exp.album_id, mode: exp.copy_name_mode, template })
      .then((p) => live && setNames(p))
      .catch(() => live && setNames(null));
    return () => {
      live = false;
    };
  }, [exp]);

  const save = async (changes: AlbumExportChange): Promise<boolean> => {
    if (albumId === null) return false;
    try {
      const before = exp;
      setExp(await call("albumexport/update_album_export", { album_id: albumId, changes }));
      if (before) {
        const u = exportUndo(before, changes);
        notify("Changed the album's export settings.", "done", "back" in u ? { label: "Undo", run: () => call("albumexport/update_album_export", { album_id: before.album_id, changes: u.back }) } : undefined, "final" in u ? { final: u.final } : undefined);
      }
      if ("enabled" in changes || "target_type" in changes) onChanged();
      return true;
    } catch (e) {
      fail(e, "Export settings");
      return false;
    }
  };

  const chooseFolder = async (target: Target) => {
    const pick = hasFolderPicker();
    if (!pick) {
      setTyping(target);
      return;
    }
    try {
      const f = await chooseFolderPath({ lead: "The copies will go into this folder:", title: target === "meural" ? "Choose the Meural card" : "Choose where the copies go" });
      if (f) await save({ target_type: target, folder: f, enabled: true });
    } catch (e) {
      fail(e, "Choosing a folder");
    }
  };

  const setTarget = async (target: Target) => {
    if (target === "google_photos" || exp?.target_type === "folder" || exp?.target_type === "meural") {
      await save({ target_type: target, enabled: true });
      return;
    }
    await chooseFolder(target);
  };

  const follow = async (jobId: number, what: string) => {
    try {
      const done = await waitForJob(jobId, 500, setJob);
      const r = (done.result ?? {}) as { added?: number; replaced?: number; removed?: number };
      const problems = jobFailures(done);
      notify(
        `${what}: ${r.added ?? 0} copied, ${r.replaced ?? 0} replaced, ${r.removed ?? 0} removed${problems.length ? `; ${problems.length} could not be done: ${problems[0]}` : ""}`,
        problems.length || done.state !== "succeeded" ? "warn" : "done",
      );
    } catch (e) {
      fail(e, what);
    }
    setJob(null);
    void load();
  };

  const refresh = async () => {
    if (!exp?.enabled) return notify(`Choose where ${albumName} is copied to first.`);
    try {
      setPreview(await call("albumexport/preview_refresh_export", { album_id: exp.album_id }));
    } catch (e) {
      fail(e, "Refresh");
    }
  };

  const doRefresh = async (removeFiles: string[]) => {
    setPreview(null);
    if (!exp) return;
    try {
      const params = { album_id: exp.album_id, ...(removeFiles.length ? { remove_files: removeFiles } : {}) };
      void follow(await call("albumexport/start_refresh_export", params), "Refresh");
    } catch (e) {
      fail(e, "Refresh");
    }
  };

  const askRebuild = async () => {
    if (!exp?.enabled) return notify(`Choose where ${albumName} is copied to first.`);
    try {
      const plan = await call("albumexport/preview_rebuild_export", { album_id: exp.album_id });
      setRebuild(plan);
    } catch (e) {
      fail(e, "Rebuild");
    }
  };

  const doRebuild = async () => {
    if (!exp) return;
    setRebuild(null);
    try {
      void follow(await call("albumexport/start_rebuild_export", { album_id: exp.album_id }), "Rebuild");
    } catch (e) {
      fail(e, "Rebuild");
    }
  };

  const shown = !!exp && (exp.enabled || open);
  const head = (
    <div className="al-head">
      <Upload size={14} aria-hidden="true" />
      <strong>Export</strong>
      {!shown && <span className="muted">Off</span>}
      <span className="spacer" />
      {shown && exp?.enabled ? (
        <button className="link" onClick={() => void save({ enabled: false })}>
          Stop exporting
        </button>
      ) : shown ? (
        <button className="link" onClick={() => setOpen(false)}>
          Not now
        </button>
      ) : (
        <button className="link" onClick={() => (albumId === null ? notify(`Write ${albumName} first; then it can be exported.`) : exp ? setOpen(true) : void load())}>
          Set up export…
        </button>
      )}
    </div>
  );

  if (!shown || !exp)
    return (
      <div className="al-section al-export">
        {head}
        <p className="muted small">{NOTE}</p>
      </div>
    );

  const target = exp.target_type;
  return (
    <div className="al-section al-export">
      {head}
      <NoRulesWarning noRules={exp.no_rules} />
      <div className="seg al-targets" role="radiogroup" aria-label="Export to">
        {(Object.keys(TARGET_WORDS) as Target[]).map((t) => (
          <button key={t} role="radio" aria-checked={target === t} className={target === t ? "on" : ""} onClick={() => void setTarget(t)}>
            {TARGET_WORDS[t]}
          </button>
        ))}
      </div>
      {!target ? (
        <p className="muted small">Choose where the copies go. Nothing is copied until you press Refresh.</p>
      ) : (
        <div className="al-export-grid">
          <span className="muted">Where</span>
          <span className="al-row-gap">
            {target === "google_photos" ? (
              <span>{exp.target_name ?? `An album called ${albumName}`}</span>
            ) : (
              <>
                <Folder size={14} aria-hidden="true" />
                <span>{exp.target_name ?? "no folder chosen"}</span>
                <button className="link" onClick={() => void chooseFolder(target)}>
                  Change…
                </button>
              </>
            )}
          </span>
          <span className="muted">Names</span>
          <span className="al-col">
            <span className="al-row-gap" role="radiogroup" aria-label="Names">
              <label>
                <input type="radio" name="al-names" checked={exp.copy_name_mode === "archive"} onChange={() => void save({ copy_name_mode: "archive" })} /> Archive names
              </label>
              <label>
                <input type="radio" name="al-names" checked={numbered} onChange={() => void save({ copy_name_mode: "template", copy_name_template: NUMBERED_TEMPLATE })} /> Numbered in order
              </label>
              {exp.copy_name_mode === "template" && !numbered && (
                <label>
                  <input type="radio" name="al-names" checked readOnly /> Own template
                </label>
              )}
            </span>
            <span className="muted small">{names?.sample.length ? `${names.sample[0].copy_name}, in the album's order` : "No photos to name yet"}</span>
          </span>
          <span className="muted">Shape</span>
          <span className="al-col">
            <span className="al-row-gap" role="radiogroup" aria-label="Shape">
              <label>
                <input type="radio" name="al-shape" checked={exp.shape === "one_folder"} onChange={() => void save({ shape: "one_folder" })} /> One folder
              </label>
              <label>
                <input type="radio" name="al-shape" checked={exp.shape === "tree"} onChange={() => void save({ shape: "tree" })} /> Keep the tree
              </label>
            </span>
            <span className="muted small">
              {target === "google_photos"
                ? "Google Photos albums cannot hold albums: everything goes into one album."
                : exp.shape === "one_folder"
                  ? "Everything in one folder, each photo once"
                  : "Each sub-album in its own folder"}
            </span>
          </span>
        </div>
      )}
      {typing && (
        <div className="al-row-gap">
          <input className="input wide" aria-label="Folder" placeholder="The card's or folder's full path, such as /media/FRAME" value={folder} onChange={(e) => setFolder(e.target.value)} />
          <button
            className="btn"
            onClick={async () => {
              if (!folder.trim()) return notify("Type the folder's full path first, such as /media/FRAME.", "warn");
              if (await save({ target_type: typing, folder: folder.trim(), enabled: true })) setTyping(null);
            }}
          >
            Use this folder
          </button>
        </div>
      )}
      {exp.enabled && target && (
        <div className="al-col al-mirror">
          <label className="al-row-gap">
            <input type="checkbox" checked={exp.sync_deletions} onChange={(e) => void save({ sync_deletions: e.target.checked })} /> {MIRROR_WORDS.label}
          </label>
          <span className="muted small">{exp.sync_deletions ? MIRROR_WORDS.on : MIRROR_WORDS.off}</span>
          <label className="al-row-gap">
            <input type="checkbox" checked={!!exp.upright} onChange={(e) => void save({ upright: e.target.checked })} /> {UPRIGHT_WORDS.label}
          </label>
          <span className="muted small">{UPRIGHT_WORDS.note}</span>
        </div>
      )}
      {preview && exp && <RefreshPreview plan={preview} target={exp.target_type} onCancel={() => setPreview(null)} onConfirm={(files) => void doRefresh(files)} />}
      {exp.enabled && target && (
        <div className="al-refresh">
          <div className="al-row-gap">
            <span>
              Since the last Refresh ({day(exp.last_refresh)}): <strong>{sinceWords(exp)}</strong>
            </span>
            <span className="spacer" />
            <button className="btn" onClick={() => void refresh()}>
              <RefreshCw size={13} aria-hidden="true" /> Refresh
            </button>
            <button className="btn" onClick={() => void askRebuild()}>
              Rebuild
            </button>
          </div>
          {rebuild ? (
            <div className="al-row-gap al-amber">
              <span>Rebuild will {planWords(rebuild)}. Only this album's own copies are deleted.</span>
              <button className="btn" onClick={() => void doRebuild()}>
                Rebuild now
              </button>
              <button className="link" onClick={() => setRebuild(null)}>
                Keep the copies
              </button>
              <NoRulesWarning noRules={rebuild.no_rules} />
            </div>
          ) : job ? (
            <span className="muted small" aria-live="polite">
              Working… {job.progress_done} done
            </span>
          ) : (
            <span className="muted small">Copies change only when you press one of these. Rebuild deletes the album's own copies and makes them again; nothing else in the folder is touched.</span>
          )}
        </div>
      )}
      {target === "google_photos" && <GoogleBox />}
    </div>
  );
}

