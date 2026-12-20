/**
 * Export the selected photos with their sidecars, optionally checking them out (Spec 3, Export,
 * check-out and check-in). Choices on the left; on the right, what the export will write for each
 * photo, with the warnings, asked of the engine whenever a choice changes.
 * The folder comes from the desktop's folder picker (or is typed in a browser) and goes to the
 * engine once; afterwards only the folder's name is shown (D-30).
 * The picture (CC-029): as the app shows it, every edit drawn (the default), or the original file;
 * the last choice is kept in this browser. RAW files and videos always go out as they are.
 * A plain copy is the default, from every way in: checking out (to edit in another app and bring
 * the changes back) is a separate tick box, "Edit them in another app…", never ticked at the
 * start and never kept for the next export. After a plain copy, a notice with Show folder; after a
 * check-out, a notice whose button opens Bring back changes (nothing opens by itself).
 * At the bottom of the choices, "Last export: <folder> · Show folder" stays (CC-061, LastExport.tsx).
 */
import { useEffect, useState } from "react";
import { call, photoImage } from "../api/client";
import type { ExportMode, ExportPicture, ExportPreview, PhotoSummary } from "../api/types";
import { Modal } from "../components/Dialogs";
import { jobFailures, waitForJob } from "../import/engine";
import { chooseFolderPath, hasFolderPicker } from "../components/FolderChooser";
import { useNotices } from "../state/notices";
import { whileChanging } from "../state/pending";
import { PICTURE_WORDS, keepPicture, keepUpright, readPicture, readSelection, readUpright, type SelectionKinds } from "./picture";
import { photoLines, summarise } from "./summary";
import { FORMATS, FORMAT_WORDS, SIDECAR_WORDS, plural, MODE_WORDS } from "./words";
import { folderName, showFolder } from "./folder";
import { LastExportLine } from "./LastExport";
import "./export.css";

/** Why Undo cannot take a check-out back. */
const CHECK_OUT_FINAL = "the copies are in the folder already. To end a check-out, open Import, Checked-out photos: bring the changes back, then keep them or turn them down.";

interface Props {
  photoIds: number[];
  onClose: () => void;
  /** Open Bring back changes for the folder just checked out to: only from the notice's button. */
  onShowCheckOuts: (folderName?: string) => void;
}

export function ExportDialog({ photoIds, onClose, onShowCheckOuts }: Props) {
  const { notify, fail } = useNotices();
  const [mode, setMode] = useState<ExportMode>("enriched");
  const [picture, setPictureState] = useState<ExportPicture>(readPicture);
  const [upright, setUprightState] = useState<boolean>(readUpright);
  const [kinds, setKinds] = useState<SelectionKinds | null>(null);
  const [photos, setPhotos] = useState<Map<number, PhotoSummary>>(new Map());
  const [eachPhoto, setEachPhoto] = useState(false);
  // A plain copy unless the operator ticks the check-out, every time the dialog opens (never kept).
  const [checkOut, setCheckOut] = useState(false);
  const [motion, setMotion] = useState(false);          // Live Photos: "Photo only" unless asked (CC-075)
  const [formats, setFormats] = useState<string[] | null>(null);
  const [folder, setFolder] = useState("");
  const [preview, setPreview] = useState<ExportPreview | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const pick = hasFolderPicker();

  useEffect(() => {
    call("checkout/get_sidecar_formats", {}).then(setFormats).catch(() => setFormats(["xmp"]));
  }, []);

  useEffect(() => {
    let live = true;
    setKinds(null);
    if (photoIds.length)
      readSelection(photoIds)
        .then((r) => {
          if (!live) return;
          setKinds(r.kinds);
          setPhotos(r.photos);
        })
        .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [photoIds]);

  const livePhotos = photoIds.filter((id) => photos.get(id)?.live_motion_id).length;

  const setPicture = (p: ExportPicture) => {
    setPictureState(p);
    keepPicture(p);
  };

  const setUpright = (on: boolean) => {
    setUprightState(on);
    keepUpright(on);
  };

  const key = `${photoIds.join(",")}|${mode}|${picture}|${upright}|${formats?.join(",")}`;
  useEffect(() => {
    if (!photoIds.length || !formats) return;
    if (!formats.length) {
      setPreview(null);
      return;
    }
    let live = true;
    call("checkout/preview_export", { photo_ids: photoIds, mode, sidecar_formats: formats, picture, upright })
      .then((p) => live && setPreview(p))
      .catch((e) => live && fail(e, "Working out what the export writes"));
    return () => {
      live = false;
    };
  }, [key]); // eslint-disable-line react-hooks/exhaustive-deps

  const toggleFormat = (f: string) =>
    setFormats((fs) => (fs ?? []).includes(f) ? (fs ?? []).filter((x) => x !== f) : [...(fs ?? []), f]);

  const choose = async () => {
    if (!pick) {
      notify("Choosing with a window needs the desktop app. Type the folder's full path instead.");
      return;
    }
    try {
      const f = await chooseFolderPath({ lead: "The photos will be exported into this folder:", title: "Choose the folder to export to" });
      if (f) setFolder(f);
    } catch (e) {
      fail(e, "Choosing a folder");
    }
  };

  const keepFormats = async () => {
    if (!formats?.length) {
      notify("Tick at least one kind of companion file first.", "warn");
      return;
    }
    try {
      setFormats(await call("checkout/set_sidecar_formats", { formats }));
      notify("Every export now starts with these companion files ticked.");
    } catch (e) {
      fail(e, "Keeping the companion files");
    }
  };

  // A check-out changes the library (the photos are marked as out): Undo waits for its step (CC-091).
  const start = () => (checkOut ? whileChanging(send) : send());
  const send = async () => {
    if (busy) {
      notify(`${busy} Wait for it to finish.`);
      return;
    }
    if (!photoIds.length) {
      notify("Select the photos to export first, then choose Export again.", "warn");
      return;
    }
    if (!formats?.length) {
      notify("Tick at least one kind of companion file. The standard notes file (.xmp) carries the dates, tags and ratings.", "warn");
      return;
    }
    if (!folder.trim()) {
      notify(pick ? "Choose the folder to export to first." : "Type the folder's full path first, such as /media/Photos/Lightroom in.", "warn");
      return;
    }
    const doing = checkOut ? "Checking out" : "Exporting";
    setBusy(`${doing} ${plural(photoIds.length, "photo")}.`);
    try {
      const jobId = await call("checkout/start_export", {
        photo_ids: photoIds, destination: folder.trim(), mode, check_out: checkOut, sidecar_formats: formats, picture, upright,
        ...(livePhotos ? { motion } : {}),
      });
      const end = await waitForJob(jobId);
      const done = Number(end.result?.changed ?? 0);
      const problems = jobFailures(end);
      const name = folderName(folder);
      const notGone = problems.length ? ` ${plural(problems.length, "photo")} could not go: ${problems.slice(0, 3).join("; ")}.` : "";
      if (end.state !== "succeeded") notify(`${doing} stopped: ${end.message ?? end.state}.`, "warn");
      if (checkOut) {
        // A gentle notice; Bring back changes opens only from its button (or the Import tab).
        notify(
          `${plural(done, "photo")} ${done === 1 ? "is" : "are"} checked out to ${name}. Bring the changes back when you're done.${notGone}`,
          problems.length ? "warn" : "done",
          done ? { label: "Bring back changes", run: () => onShowCheckOuts(name) } : undefined,
          done ? { final: CHECK_OUT_FINAL } : undefined,
        );
      } else {
        const where = folder.trim();
        notify(
          `Exported ${plural(done, "photo")} to ${name}.${notGone}`,
          problems.length ? "warn" : "done",
          done ? { label: "Show folder", run: () => void showFolder(where, name, notify) } : undefined,
        );
      }
      if (done) onClose();
    } catch (e) {
      fail(e, doing);
    } finally {
      setBusy(null);
    }
  };

  return (
    <Modal
      title={`Export ${plural(photoIds.length, "photo")}`}
      className="export-dialog"
      onClose={onClose}
      back
      foot={
        <>
          <span className="muted small">{busy ?? "The archive files are only read; nothing in the archive changes."}</span>
          <span className="spacer" />
          <button className="btn" onClick={onClose}>
            Cancel
          </button>
          <button className="btn primary" onClick={() => void start()}>
            {checkOut ? "Check out" : "Export"} {plural(photoIds.length, "photo")}
          </button>
        </>
      }
    >
      <div className="ex-columns">
        <div className="col ex-choices">
          <label className="col">
            Folder
            <div className="row-gap">
              <input
                className="input wide ex-folder"
                aria-label="Folder"
                placeholder={pick ? "Choose a folder" : "The full path, such as /media/Photos/Lightroom in"}
                value={folder}
                onChange={(e) => setFolder(e.target.value)}
              />
              <button className="btn" onClick={() => void choose()}>
                Choose…
              </button>
            </div>
          </label>

          <div className="col" role="radiogroup" aria-label="The pictures">
            The pictures
            {(["edited", "original"] as const).map((p) => (
              <label key={p} className="row-gap">
                <input type="radio" name="ex-picture" checked={picture === p} onChange={() => setPicture(p)} />
                {PICTURE_WORDS[p]}
              </label>
            ))}
            <span className="muted small">
              {picture === "edited"
                ? "Crops, turns, straightening and colour fixes made in the app are drawn into each copy, at full size."
                : "Each photo goes out exactly as it is in the archive. Edits made in the app stay in the app."}
            </span>
          </div>

          {livePhotos > 0 && (
            <div className="col" role="radiogroup" aria-label="Live Photos">
              {livePhotos === 1 ? "1 Live Photo" : `${livePhotos} Live Photos`}
              {([false, true] as const).map((m) => (
                <label key={String(m)} className="row-gap">
                  <input type="radio" name="ex-motion" checked={motion === m} onChange={() => setMotion(m)} />
                  {m ? "Photo and motion" : "Photo only"}
                </label>
              ))}
              <span className="muted small">
                {motion
                  ? "Each Live Photo goes out as its photo and its short movie, with the same name, so a phone or Apple Photos shows it moving again."
                  : "Each Live Photo goes out as its photo only."}
              </span>
            </div>
          )}

          <div className="col">
            <label className="row-gap ex-upright">
              <input type="checkbox" checked={upright} onChange={(e) => setUpright(e.target.checked)} />
              Turn photos upright for old photo frames
            </label>
            <span className="muted small">
              Some older photo frames and TVs show a photo on its side when the camera only noted which way up it
              was held. With this ticked, those photos are turned in the copy itself. Your archive is not changed.
            </span>
          </div>

          <div className="col">
            Dates, tags and ratings
            <div className="seg" role="radiogroup" aria-label="Export mode">
              {(["enriched", "original"] as const).map((m) => (
                <button key={m} role="radio" aria-checked={mode === m} className={mode === m ? "on" : ""} onClick={() => setMode(m)}>
                  {MODE_WORDS[m]}
                </button>
              ))}
            </div>
            <span className="muted small">
              {mode === "enriched"
                ? "The copies carry the dates, tags, places and ratings you have in the app. Anything you have not approved yet goes out as it was imported."
                : "The files exactly as they were imported, without what you added in the app."}
            </span>
          </div>

          <fieldset className="col ex-formats">
            <legend>Companion files to write beside the photos</legend>
            {FORMATS.map((f) => (
              <label key={f} className="row-gap">
                <input type="checkbox" checked={!!formats?.includes(f)} onChange={() => toggleFormat(f)} />
                {FORMAT_WORDS[f]}
              </label>
            ))}
            <span className="muted small">Google Takeout .json and .picasa.ini are read on import only, never exported.</span>
            <button className="link small" onClick={() => void keepFormats()}>
              Use these for every export
            </button>
          </fieldset>

          <div className="col ex-more">
            <label className="row-gap">
              <input type="checkbox" checked={checkOut} onChange={(e) => setCheckOut(e.target.checked)} />
              Edit them in another app and bring the changes back (check out)
            </label>
            {checkOut && (
              <span className="muted small">
                The app notes that these photos are out in this folder. When you have finished editing, choose Bring back
                changes (Import tab › Checked-out photos) to look at what changed and keep it in the archive.
              </span>
            )}
          </div>

          <LastExportLine />
        </div>

        <aside className="ex-preview" aria-label="What the export writes">
          {!photoIds.length ? (
            <p className="muted">No photos are selected. Select photos in the grid, then choose Export.</p>
          ) : !preview ? (
            <p className="muted">{formats?.length === 0 ? "Tick a kind of companion file to see what goes out." : "Working out what goes out…"}</p>
          ) : (
            <>
              <p>
                <strong>{plural(preview.photos, "photo")}</strong>, {plural(preview.files, "file")} in all
              </p>
              <ul className="ex-summary" aria-label="In short">
                {summarise({ preview, mode, picture, kinds, photos }).map((l) => (
                  <li key={l.key} className={l.warn ? "ex-warning" : "ex-note"} role="note">
                    {l.text}
                  </li>
                ))}
              </ul>
              <button className="link small" aria-expanded={eachPhoto} onClick={() => setEachPhoto((v) => !v)}>
                {eachPhoto ? "Hide each photo" : "Show each photo"}
              </button>
              {eachPhoto && (
                <>
                  <ul className="ex-items" aria-label="Each photo">
                    {preview.sample.map((it) => {
                      const ph = photos.get(it.photo_id);
                      const lines = photoLines(it, preview, picture);
                      const sidecars = it.sidecars.filter((sc) => sc.name);
                      return (
                        <li key={it.photo_id} className="ex-item">
                          {ph ? <img className="co-thumb" alt="" src={photoImage(ph, "small")} /> : <span className="co-thumb ex-nothumb" aria-hidden="true" />}
                          <div className="col">
                            <span className="ex-name">{ph?.file_name ?? "Reading its name…"}</span>
                            {lines.map((l) => (
                              <span key={l.key} className={`small ${l.warn ? "ex-photo-note" : "muted"}`}>
                                {l.text}
                              </span>
                            ))}
                            {sidecars.map((sc) => (
                              <span key={sc.name} className={`muted small${sc.action === "not_exported" ? " ex-skipped" : ""}`}>
                                {sc.name}: {SIDECAR_WORDS[sc.action]}
                              </span>
                            ))}
                            {!lines.length && !sidecars.length && <span className="muted small">Nothing more than the summary says.</span>}
                          </div>
                        </li>
                      );
                    })}
                  </ul>
                  {preview.photos > preview.sample.length && (
                    <p className="muted small">The first {preview.sample.length} are shown; the summary counts all {preview.photos.toLocaleString()}.</p>
                  )}
                </>
              )}
            </>
          )}
        </aside>
      </div>
    </Modal>
  );
}
