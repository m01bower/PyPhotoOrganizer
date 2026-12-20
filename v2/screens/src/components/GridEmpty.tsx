/**
 * What the photo grid says when it shows no photo (a fresh start, or a view with none).
 *
 * With no photo in the archive at all, the first steps as a card: where the archive goes (an
 * archive disk, ticked once there is one) and the first import, each with its button, and Help.
 * With photos in the archive but none in this view: that this view has none, and the way back
 * (clear the filter bar, or All photos). Every button acts; none is greyed out.
 */
import { useLibraryVersion } from "../state/changes";
import { useEffect, useState } from "react";
import { CircleCheck, CircleHelp, Download, FilterX, HardDrive, Images } from "lucide-react";
import { call } from "../api/client";
import { makeFilter } from "../api/filters";
import { JustImportedNote } from "../import/JustImportedNote";
import { useSetupScreen } from "../setup/SetupGate";

interface Props {
  /** The filter bar holds rules of its own (Clear empties it). */
  filtered: boolean;
  /** The view is not All photos (a sidebar list, album or folder). */
  narrowed: boolean;
  /** The view's name, for the words. */
  title: string;
  /** The view is Just imported: say why it is empty (the last import added nothing new). */
  justImported?: boolean;
  onDisks: () => void;
  onImport: () => void;
  onHelp: () => void;
  onClearFilter: () => void;
  onAllPhotos: () => void;
}

interface Library {
  photos: number;
  disks: number;
}

export function GridEmpty({ filtered, narrowed, title, justImported = false, onDisks, onImport, onHelp, onClearFilter, onAllPhotos }: Props) {
  const [lib, setLib] = useState<Library | null>(null);
  const setup = useSetupScreen();
  const version = useLibraryVersion("photos", "storage");
  useEffect(() => {
    let live = true;
    Promise.all([
      call("filters/list_photos", { filter: { ...makeFilter(), include_in_review: true }, page_size: 1 }),
      call("storage/list_storage_roots", { kind: "archive", page_size: 50 }),
    ])
      .then(([p, r]) => live && setLib({ photos: p.total ?? p.items.length, disks: r.items.length }))
      .catch(() => live && setLib({ photos: 1, disks: 1 }));   // unknown: say only that this view is empty
    return () => {
      live = false;
    };
  }, [version]);

  if (!lib) return <div className="grid-empty muted">Loading photos…</div>;

  if (lib.photos === 0) {
    const hasDisk = lib.disks > 0;
    return (
      <div className="grid-empty">
        <section className="empty-card" aria-label="Getting started">
          <Images size={28} aria-hidden="true" className="empty-icon" />
          <h2>No photos yet</h2>
          <p className="muted">
            {hasDisk
              ? "The archive disk is ready. Import photos from a folder, a camera card or a phone; they are copied into the archive and show here."
              : "Two steps to your archive: choose the disk the archive goes on, then import photos from a folder, a camera card or a phone."}
          </p>
          <ol className="empty-steps">
            <li className={hasDisk ? "done" : ""}>
              {hasDisk ? <CircleCheck size={16} aria-hidden="true" /> : <span className="step-no">1</span>}
              <span className="step-words">
                <strong>Choose where the archive goes</strong>
                <span className="muted small">{hasDisk ? `Done: ${lib.disks} archive disk${lib.disks === 1 ? "" : "s"}.` : "One folder on this computer or an external disk: PhotoVault, VideoVault, PhotoRevisions and DeletedVault are made inside it."}</span>
              </span>
              <button className={`btn${hasDisk ? "" : " primary"}`} onClick={hasDisk || !setup ? onDisks : setup.openSetup}>
                <HardDrive size={14} aria-hidden="true" /> {hasDisk ? "Archive and disks" : setup ? "Set up my folders…" : "Choose the archive disk…"}
              </button>
            </li>
            <li>
              <span className="step-no">2</span>
              <span className="step-words">
                <strong>Import your photos</strong>
                <span className="muted small">Copies by default: your originals stay where they are.</span>
              </span>
              <button className={`btn${hasDisk ? " primary" : ""}`} onClick={onImport}>
                <Download size={14} aria-hidden="true" /> Import… <span className="kbd">Ctrl+I</span>
              </button>
            </li>
          </ol>
          <button className="link small" onClick={onHelp}>
            <CircleHelp size={13} aria-hidden="true" /> Getting started in Help
          </button>
        </section>
      </div>
    );
  }

  if (justImported && !filtered) {
    return (
      <div className="grid-empty">
        <section className="empty-card" aria-label="Nothing new in Just imported">
          <Download size={28} aria-hidden="true" className="empty-icon" />
          <h2>No new photos from your last import</h2>
          <p className="muted">
            <JustImportedNote />
          </p>
          <div className="empty-actions">
            <button className="btn primary" onClick={onImport}>
              <Download size={14} aria-hidden="true" /> Import… <span className="kbd">Ctrl+I</span>
            </button>
            <button className="btn" onClick={onAllPhotos}>
              <Images size={14} aria-hidden="true" /> Show all photos
            </button>
          </div>
        </section>
      </div>
    );
  }

  return (
    <div className="grid-empty">
      <section className="empty-card" aria-label="No photos here">
        <FilterX size={28} aria-hidden="true" className="empty-icon" />
        <h2>No photos here</h2>
        <p className="muted">
          {filtered
            ? `No photo of ${title} matches the filter on the bar.`
            : narrowed
              ? `${title} has no photos now.`
              : "No photo matches this view."}{" "}
          The archive holds {lib.photos.toLocaleString()} photo{lib.photos === 1 ? "" : "s"}.
        </p>
        <div className="empty-actions">
          {filtered && (
            <button className="btn primary" onClick={onClearFilter}>
              <FilterX size={14} aria-hidden="true" /> Clear the filter
            </button>
          )}
          <button className={`btn${filtered ? "" : " primary"}`} onClick={onAllPhotos}>
            <Images size={14} aria-hidden="true" /> Show all photos
          </button>
        </div>
      </section>
    </div>
  );
}
