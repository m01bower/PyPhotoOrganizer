/**
 * Export the selected photos with their sidecars, optionally checking them out (Spec 3, Export,
 * check-out and check-in). Choices on the left; on the right, what the export will write for each
 * photo, with the warnings, asked of the engine whenever a choice changes.
 * The folder comes from the desktop's folder picker (or is typed in a browser) and goes to the
 * engine once; afterwards only the folder's name is shown (D-30).
 */
import { useEffect, useState } from "react";
import { call } from "../api/client";
import type { ExportMode, ExportPreview } from "../api/types";
import { Modal } from "../components/Dialogs";
import { desktopFolderPicker, jobFailures, waitForJob } from "../import/engine";
import { useNotices } from "../state/notices";
import { FORMATS, FORMAT_WORDS, IMAGE_WORDS, SIDECAR_WORDS, plural } from "./words";
import "./export.css";

interface Props {
  photoIds: number[];
  onClose: () => void;
  /** Open the checked-out list (after a check-out). */
  onShowCheckOuts: () => void;
}

export function ExportDialog({ photoIds, onClose, onShowCheckOuts }: Props) {
  const { notify, fail } = useNotices();
  const [mode, setMode] = useState<ExportMode>("enriched");
  const [checkOut, setCheckOut] = useState(true);
  const [formats, setFormats] = useState<string[] | null>(null);
  const [folder, setFolder] = useState("");
  const [preview, setPreview] = useState<ExportPreview | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const pick = desktopFolderPicker();

  useEffect(() => {
    call("checkout/get_sidecar_formats", {}).then(setFormats).catch(() => setFormats(["xmp"]));
  }, []);

  const key = `${photoIds.join(",")}|${mode}|${formats?.join(",")}`;
  useEffect(() => {
    if (!photoIds.length || !formats) return;
    if (!formats.length) {
      setPreview(null);
      return;
    }
    let live = true;
    call("checkout/preview_export", { photo_ids: photoIds, mode, sidecar_formats: formats })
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
      const f = await pick({ title: "Choose the folder to export to" });
      if (f) setFolder(f);
    } catch (e) {
      fail(e, "Choosing a folder");
    }
  };

  const keepFormats = async () => {
    if (!formats?.length) {
      notify("Tick at least one sidecar type first.", "warn");
      return;
    }
    try {
      setFormats(await call("checkout/set_sidecar_formats", { formats }));
      notify("These sidecar types are now the default for every export.");
    } catch (e) {
      fail(e, "Keeping the sidecar types");
    }
  };

  const start = async () => {
    if (busy) {
      notify(`${busy} Wait for it to finish.`);
      return;
    }
    if (!photoIds.length) {
      notify("Select the photos to export first, then choose Export again.", "warn");
      return;
    }
    if (!formats?.length) {
      notify("Tick at least one sidecar type. Standard XMP carries the archive's knowledge.", "warn");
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
        photo_ids: photoIds, destination: folder.trim(), mode, check_out: checkOut, sidecar_formats: formats,
      });
      const end = await waitForJob(jobId);
      const done = Number(end.result?.changed ?? 0);
      const problems = jobFailures(end);
      if (end.state !== "succeeded") notify(`${doing} stopped: ${end.message ?? end.state}.`, "warn");
      notify(
        `${checkOut ? "Checked out" : "Exported"} ${plural(done, "photo")}, ${plural(Number(end.result?.files ?? 0), "file")} written.` +
          (problems.length ? ` ${plural(problems.length, "photo")} could not go: ${problems.slice(0, 3).join("; ")}.` : ""),
        problems.length ? "warn" : "done",
      );
      if (done) {
        onClose();
        if (checkOut) onShowCheckOuts();
      }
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
                className="input wide"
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

          <div className="col">
            What goes out
            <div className="seg" role="radiogroup" aria-label="Export mode">
              {(["enriched", "original"] as const).map((m) => (
                <button key={m} role="radio" aria-checked={mode === m} className={mode === m ? "on" : ""} onClick={() => setMode(m)}>
                  {m === "enriched" ? "Enriched" : "Original"}
                </button>
              ))}
            </div>
            <span className="muted small">
              {mode === "enriched"
                ? "The sidecar as imported, plus the archive's approved dates, keywords, places and ratings. Anything not yet approved goes out as it was imported."
                : "Every sidecar exactly as it was imported, byte for byte."}
            </span>
          </div>

          <label className="row-gap">
            <input type="checkbox" checked={checkOut} onChange={(e) => setCheckOut(e.target.checked)} />
            Check out, to edit in another app and check back in
          </label>

          <fieldset className="col ex-formats">
            <legend>Sidecar types to write</legend>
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
        </div>

        <aside className="ex-preview" aria-label="What the export writes">
          {!photoIds.length ? (
            <p className="muted">No photos are selected. Select photos in the grid, then choose Export.</p>
          ) : !preview ? (
            <p className="muted">{formats?.length === 0 ? "Tick a sidecar type to see what goes out." : "Working out what goes out…"}</p>
          ) : (
            <>
              <p>
                <strong>{plural(preview.photos, "photo")}</strong>, {plural(preview.files, "file")} in all
              </p>
              {preview.warnings.map((w) => (
                <p key={w} className="ex-warning" role="note">
                  {w}
                </p>
              ))}
              <ul className="ex-items">
                {preview.sample.map((it) => (
                  <li key={it.photo_id}>
                    <div>
                      Photo {it.photo_id}: {IMAGE_WORDS[it.image_action]}
                    </div>
                    {it.sidecars.map((s) => (
                      <div key={s.name} className={`muted small${s.action === "not_exported" ? " ex-skipped" : ""}`}>
                        {s.name}: {SIDECAR_WORDS[s.action]}
                      </div>
                    ))}
                    {it.warnings.map((w) => (
                      <div key={w} className="ex-warning small">
                        {w}
                      </div>
                    ))}
                  </li>
                ))}
              </ul>
              {preview.photos > preview.sample.length && (
                <p className="muted small">The first {preview.sample.length} are shown.</p>
              )}
            </>
          )}
        </aside>
      </div>
    </Modal>
  );
}
