/**
 * "Where should your backup go?" (CC-077): asked right where a backup is wanted, never an error about a
 * missing folder. The engine suggests a folder named PyPhotoOrganizer-Backup on a disk the photos are NOT on
 * (backup.get_backup_suggestion); a place on the photos' own disk is allowed only after a plain warning
 * (backup.check_backup_place, then set_backup_place with same_disk_ok). Every folder is confirmed first in
 * "Is this the right folder?" (components/FolderChooser, CC-078): the folder chosen IS the backup folder;
 * only a whole disk gets one folder made, PyPhotoOrganizer-Backup. Later is remembered
 * (backup.set_backup_later): the main window's reminder then shows until a folder is chosen.
 *
 * - BackupWhereChooser: the question itself (Setup's last step uses it as it is).
 * - BackupWhereWindow: the same in a window; after a folder is chosen, `then` runs (the backup starts).
 * - BackupWhereAtStart: a library with no backup folder is asked once when the app starts.
 */
import { FolderOpen, HardDrive, TriangleAlert } from "lucide-react";
import { useEffect, useState } from "react";
import { ApiCallError, call } from "../api/client";
import type { BackupPlace, BackupStatus } from "../api/types";
import { Modal } from "../components/Dialogs";
import { chooseFolder, confirmFolder, hasFolderPicker, type ChooseOptions, type Chosen } from "../components/FolderChooser";
import { folderErrorWords } from "./BackupPage";
import { bytesWords } from "./backupWords";
import "./backup.css";

export const WHERE_TITLE = "Where should your backup go?";
export const WHY_LINE = "Keep a second copy on a different disk, so one broken disk can't lose your photos.";

/** A backup refused only because no folder is chosen yet: ask where it goes instead of showing an error. */
export function needsBackupFolder(e: unknown): boolean {
  return e instanceof ApiCallError && e.code === "PRECONDITION_FAILED" && (e.details.reason === "no_backup_root" || e.details.reason === "no_backup_folder");
}

/** "Is this the right folder?" for the backup (CC-078): the exact folder, a whole disk offers to make one folder. */
export const BACKUP_FOLDER_OPTIONS: ChooseOptions = {
  title: "Choose the folder the backup should be in",
  lead: "Your backup will be in this folder:",
  check: async (folder) => {
    const c = await call("backup/check_backup_place", { location: folder });
    const name = c.folder.split(/[\\/]/).filter(Boolean).pop() ?? "PyPhotoOrganizer-Backup";
    return {
      final: c.folder,
      problem: c.problem ? `${c.problem.replace(/\.$/, "")}.` : null,
      wholeDisk: c.whole_disk
        ? { words: "You picked the whole disk. Backups need a folder of their own.", makeLabel: `Make the folder ${name} here` }
        : null,
      warning: c.same_disk && !c.whole_disk ? c.warning : null,
      note: c.backup_here
        ? "A backup made before is in this folder. It is used as it is; nothing new is made."
        : !c.exists
          ? "This folder is made when you say Yes."
          : null,
    };
  },
};

export function BackupWhereChooser({ onChosen, onLater, laterNote }: {
  onChosen: (s: BackupStatus) => void;
  onLater: () => void;
  /** Under the Later button, e.g. "The reminder stays until you choose." */
  laterNote?: string;
}) {
  const pick = hasFolderPicker();
  const [suggestion, setSuggestion] = useState<BackupPlace | null>(null);
  const [typed, setTyped] = useState("");
  const [sameDisk, setSameDisk] = useState<{ chosen: Chosen; warning: string } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let live = true;
    call("backup/get_backup_suggestion", {})
      .then((s) => live && setSuggestion(s))
      .catch(() => live && setSuggestion({ folder: null, name: "PyPhotoOrganizer-Backup", disk: null, other_disk: false, free_bytes: null, words: "", why: WHY_LINE }));
    return () => {
      live = false;
    };
  }, []);

  /** Nothing is saved before the operator said Yes in "Is this the right folder?". */
  const use = async (chosen: Chosen | null, sameDiskOk = chosen?.warned ?? false) => {
    if (!chosen || busy) return;
    setError(null);
    setBusy(true);
    try {
      setSameDisk(null);
      onChosen(await call("backup/set_backup_place", { location: chosen.folder, same_disk_ok: sameDiskOk, make_folder: chosen.makeFolder }));
    } catch (e) {
      if (e instanceof ApiCallError && e.details.needs === "confirm_same_disk") {
        setSameDisk({ chosen, warning: e.message });
        return;
      }
      setError(folderErrorWords(e));
    } finally {
      setBusy(false);
    }
  };

  const confirmTyped = async (folder: string) => {
    try {
      await use(await confirmFolder(folder, BACKUP_FOLDER_OPTIONS));
    } catch (e) {
      setError(`The folder could not be looked at: ${e instanceof Error ? e.message : String(e)}.`);
    }
  };

  const chooseOther = async () => {
    if (!pick) {
      if (!typed.trim()) setError("Type the full path of the folder first, such as /media/you/MyDisk/PyPhotoOrganizer-Backup.");
      else await confirmTyped(typed.trim());
      return;
    }
    try {
      await use(await chooseFolder(BACKUP_FOLDER_OPTIONS));
    } catch (e) {
      setError(`The folder picker did not open: ${e instanceof Error ? e.message : String(e)}.`);
    }
  };

  return (
    <div className="bk-where">
      <p className="bk-where-why">{WHY_LINE}</p>
      {suggestion === null ? (
        <p className="muted">Looking for a disk…</p>
      ) : suggestion.folder ? (
        <div className="bk-where-suggest" aria-label="Suggested place">
          <HardDrive size={28} aria-hidden />
          <div className="bk-where-words">
            <strong>Suggested</strong>
            <span className="bk-folder-big">{suggestion.folder}</span>
            <span className="muted">
              Another disk than your photos{suggestion.free_bytes ? `, ${bytesWords(suggestion.free_bytes)} free` : ""}.
            </span>
          </div>
          <button className="btn primary bk-where-go" onClick={() => void confirmTyped(suggestion.folder as string)}>
            {busy ? "Getting it ready…" : "Use this place"}
          </button>
        </div>
      ) : (
        <p className="bk-where-none">{suggestion.words || "No other disk is connected now. Plug in a USB disk (or connect to your home server), then choose it, or choose Later."}</p>
      )}
      {sameDisk && (
        <div className="bk-where-warn" role="alert">
          <TriangleAlert size={22} aria-hidden />
          <div className="bk-where-words">
            <strong>Same disk as your photos</strong>
            <span>{sameDisk.warning}</span>
            <span className="bk-folder-big">{sameDisk.chosen.final}</span>
            <div className="bk-buttons">
              <button className="btn bk-where-go" onClick={() => void use(sameDisk.chosen, true)}>
                Use it anyway
              </button>
              <button className="btn primary bk-where-go" onClick={() => void chooseOther()}>
                Choose another place…
              </button>
            </div>
          </div>
        </div>
      )}
      {!pick && (
        <div className="bk-chooser">
          <input
            className="input wide"
            aria-label="Backup folder on this computer"
            placeholder="The full path, such as /media/you/MyDisk/PyPhotoOrganizer-Backup"
            value={typed}
            onChange={(e) => setTyped(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && void chooseOther()}
          />
        </div>
      )}
      {error && (
        <p className="st-error" role="alert">
          {error}
        </p>
      )}
      <div className="bk-where-actions">
        <button className="btn bk-where-go" onClick={() => void chooseOther()}>
          <FolderOpen size={18} aria-hidden /> {suggestion?.folder ? "Choose another place…" : "Choose a place…"}
        </button>
        <button className="btn bk-where-go" onClick={onLater}>
          Later
        </button>
        {laterNote && <span className="muted">{laterNote}</span>}
      </div>
    </div>
  );
}

/** The question in a window. then: what to do once a folder is chosen (start the backup). */
export function BackupWhereWindow({ onClose, then }: { onClose: () => void; then?: (s: BackupStatus) => void }) {
  const later = () => {
    void call("backup/set_backup_later", {}).catch(() => undefined);
    onClose();
  };
  return (
    <Modal title={WHERE_TITLE} onClose={later} className="bk-where-window">
      <BackupWhereChooser
        onChosen={(s) => {
          onClose();
          then?.(s);
        }}
        onLater={later}
        laterNote="A reminder stays in the main window until you choose."
      />
    </Modal>
  );
}

/**
 * Asked once at start: a set-up library with no backup folder that was never asked (or Later'd) gets the
 * question. Nothing is backed up from here: the first backup runs by itself after the first import.
 */
export function BackupWhereAtStart() {
  const [open, setOpen] = useState(false);
  useEffect(() => {
    let live = true;
    // Only a library that has its archive folder (Setup done) is asked.
    Promise.all([call("backup/get_backup_status", {}), call("storage/list_storage_roots", { kind: "archive", page_size: 1 })])
      .then(([s, roots]) => live && setOpen(s.state === "not_set_up" && !s.folder_asked && roots.items.length > 0))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, []);
  if (!open) return null;
  return <BackupWhereWindow onClose={() => setOpen(false)} then={() => window.dispatchEvent(new CustomEvent("pyphoto:backup-chosen"))} />;
}
