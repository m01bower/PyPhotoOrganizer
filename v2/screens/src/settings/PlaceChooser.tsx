/**
 * Choosing where the delete vault or the prior revisions go (CC-026), used by Delete marked photos
 * when the vault cannot be made beside the archive, and by Settings › Archive and disks. The chosen
 * folder is the place: the app keeps its own "Delete vault" or "Prior revisions" folder inside it, so
 * the full folder it will use is shown (storage.preview_root_place) before anything is saved
 * (storage.set_root_place). With the desktop app the button opens the folder picker; in a browser the
 * folder is typed.
 */
import { useState } from "react";
import { ApiCallError, call } from "../api/client";
import type { EnsuredRoot, SpecialKind } from "../api/types";
import { chooseFolderPath, hasFolderPicker } from "../components/FolderChooser";
import "./place.css";

const plain = (e: unknown): string => (e instanceof ApiCallError ? e.plain : e instanceof Error ? e.message : String(e));

export const PLACE_WORDS: Record<SpecialKind, { goes: string; title: string }> = {
  delete_vault: { goes: "Deleted photos will go to", title: "Choose where deleted photos go" },
  prior_revision: { goes: "Prior revisions will be kept in", title: "Choose where prior revisions are kept" },
};

export function PlaceChooser({ kind, label, onDone }: {
  kind: SpecialKind;
  /** The button's words, such as "Choose where deleted photos go…". */
  label: string;
  /** Saved: the root now in use and the full folder it uses. */
  onDone: (r: EnsuredRoot, place: string) => void;
}) {
  const pick = hasFolderPicker();
  const [typed, setTyped] = useState("");
  const [chosen, setChosen] = useState<{ folder: string; place: string } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const show = async (folder: string) => {
    setError(null);
    setChosen(null);
    try {
      setChosen({ folder, place: await call("storage/preview_root_place", { kind, location: folder }) });
    } catch (e) {
      setError(`That folder cannot be used: ${plain(e)}.`);
    }
  };

  const choose = async () => {
    if (!pick) {
      if (!typed.trim()) setError("Type the full path of a folder first, such as /media/photos or D:\\Photos.");
      else await show(typed.trim());
      return;
    }
    try {
      const folder = await chooseFolderPath({ lead: "This folder will be used:", title: PLACE_WORDS[kind].title });
      if (folder) await show(folder);
    } catch (e) {
      setError(`The folder picker did not open: ${plain(e)}.`);
    }
  };

  const use = async () => {
    if (!chosen || busy) return;
    setBusy(true);
    try {
      onDone(await call("storage/set_root_place", { kind, location: chosen.folder }), chosen.place);
      setChosen(null);
    } catch (e) {
      setError(`That folder cannot be used: ${plain(e)}.`);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="st-place">
      {!pick && (
        <input
          className="input wide"
          aria-label="Folder on this computer"
          placeholder="The full path, such as /media/photos or D:\Photos"
          value={typed}
          onChange={(e) => {
            setTyped(e.target.value);
            setChosen(null);
          }}
        />
      )}
      <button className="btn" onClick={() => void choose()}>
        {label}
      </button>
      {chosen && (
        <div className="st-place-confirm" role="group" aria-label="Where it will go">
          <p>
            {PLACE_WORDS[kind].goes} <span className="mono">{chosen.place}</span>
          </p>
          <button className="btn primary" onClick={() => void use()}>
            {busy ? "Saving…" : "Use this place"}
          </button>
        </div>
      )}
      {error && (
        <p className="st-error" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}
