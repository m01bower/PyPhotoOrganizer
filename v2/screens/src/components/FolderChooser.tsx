/**
 * The ONLY way a screen gets a folder from the desktop folder picker (CC-078). An architecture test
 * (folderChooser.test.tsx) fails when any other file reaches the desktop picker itself.
 *
 * Why: the Linux folder picker can hand back the highlighted subfolder instead of the folder the
 * operator is in ("$Windows.~WS" on a Windows disk, PhotoVault in Setup), and a folder name typed on top
 * of a picked folder made a second level. So every choice:
 * 1. opens the desktop picker (chooseFolder), or takes a typed path (confirmFolder);
 * 2. always shows "Is this the right folder?" with the full path in large text, and Yes, use this folder /
 *    Up one level / Choose again / Cancel. Nothing is created, saved or started before Yes;
 * 3. refuses system and hidden folders with a plain reason (folderRules.ts, the engine's rule too), and
 *    offers the folder above (Up one level), which is where the operator most likely was;
 * 4. with a `check` (backup): the path shown is the exact final one; a whole disk offers ONE button to
 *    make the one named folder there ("Make the folder PyPhotoOrganizer-Backup here").
 */
import { CornerLeftUp, FolderCheck, FolderOpen, TriangleAlert } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { Modal } from "./Dialogs";
import { parentFolder, systemFolderReason } from "./folderRules";
import "./folderChooser.css";

interface DesktopBridge {
  pickFolder?: (options?: { title?: string; defaultPath?: string }) => Promise<string | null>;
}

function nativePicker(): DesktopBridge["pickFolder"] | null {
  const bridge = (window as unknown as { pyphotoDesktop?: DesktopBridge }).pyphotoDesktop;
  return bridge && typeof bridge.pickFolder === "function" ? bridge.pickFolder : null;
}

/** True in the desktop app, where a folder picker opens; a browser types the path instead. */
export function hasFolderPicker(): boolean {
  return nativePicker() !== null;
}

/** What a screen's own check says about a folder (backup: backup.check_backup_place). */
export interface FolderCheck {
  /** The exact folder that will be used or made. */
  final: string;
  problem?: string | null;
  /** A whole disk: the words, and the one button that makes the one folder named in `final`. */
  wholeDisk?: { words: string; makeLabel: string } | null;
  /** Shown above the buttons, the choice is still allowed (e.g. an existing backup is used as it is). */
  note?: string | null;
  /** A warning the operator must see before Yes (the photos' own disk); Yes then counts as "use it anyway". */
  warning?: string | null;
}

export interface ChooseOptions {
  /** The desktop picker's title. */
  title: string;
  defaultPath?: string;
  /** Above the path: "Your backup will be in this folder:". */
  lead?: string;
  check?: (folder: string) => Promise<FolderCheck>;
}

export interface Chosen {
  /** The folder confirmed (picked, or the one above it). */
  folder: string;
  /** The exact folder used: folder itself, or the one folder to make on a whole disk. */
  final: string;
  /** Yes was "Make the folder … here" on a whole disk. */
  makeFolder: boolean;
  /** Yes was said with the check's warning on screen. */
  warned: boolean;
}

type Answer = { kind: "yes"; chosen: Chosen } | { kind: "again"; from: string } | { kind: "cancel" };

/** The questions open now: closed (as Cancel) by closeFolderConfirms. */
const open = new Set<() => void>();

/** Close every "Is this the right folder?" still open, as Cancel (a window closing; tests between cases). */
export function closeFolderConfirms(): void {
  for (const close of [...open]) close();
}

function ask(folder: string, opts: ChooseOptions, canPickAgain: boolean): Promise<Answer> {
  return new Promise((resolve) => {
    const host = document.createElement("div");
    document.body.appendChild(host);
    const root = createRoot(host);
    let ended = false;
    const done = (a: Answer) => {
      if (ended) return;
      ended = true;
      open.delete(cancel);
      queueMicrotask(() => {
        root.unmount();
        host.remove();
      });
      resolve(a);
    };
    const cancel = () => done({ kind: "cancel" });
    open.add(cancel);
    root.render(<ConfirmFolder start={folder} opts={opts} canPickAgain={canPickAgain} onAnswer={done} />);
  });
}

/**
 * Open the desktop folder picker, then ask "Is this the right folder?". Null when the operator cancels, or
 * when there is no desktop picker (a browser: use confirmFolder with the typed path).
 */
export async function chooseFolder(opts: ChooseOptions): Promise<Chosen | null> {
  const pick = nativePicker();
  if (!pick) return null;
  let from = opts.defaultPath;
  for (;;) {
    const picked = await pick({ title: opts.title, defaultPath: from });
    if (!picked) return null;
    const a = await ask(picked, opts, true);
    if (a.kind === "yes") return a.chosen;
    if (a.kind === "cancel") return null;
    from = a.from;
  }
}

/** A typed (or suggested) path: the same "Is this the right folder?"; Choose again opens the picker when there is one. */
export async function confirmFolder(folder: string, opts: ChooseOptions): Promise<Chosen | null> {
  const a = await ask(folder, opts, hasFolderPicker());
  if (a.kind === "yes") return a.chosen;
  if (a.kind === "again") return chooseFolder({ ...opts, defaultPath: a.from });
  return null;
}

/** The plain folder, or null: for screens that need nothing but the folder confirmed. */
export async function chooseFolderPath(opts: ChooseOptions): Promise<string | null> {
  return (await chooseFolder(opts))?.final ?? null;
}

interface Looked {
  folder: string;
  check: FolderCheck | null;
  rule: string | null;
}

function ConfirmFolder({ start, opts, canPickAgain, onAnswer }: { start: string; opts: ChooseOptions; canPickAgain: boolean; onAnswer: (a: Answer) => void }) {
  const [looked, setLooked] = useState<Looked | null>(null);
  const [error, setError] = useState<string | null>(null);

  const look = useCallback(
    async (folder: string) => {
      setLooked(null);
      setError(null);
      const rule = systemFolderReason(folder);
      if (rule || !opts.check) {
        setLooked({ folder, check: null, rule });
        return;
      }
      try {
        setLooked({ folder, check: await opts.check(folder), rule: null });
      } catch (e) {
        setError(e instanceof Error ? e.message : String(e));
        setLooked({ folder, check: null, rule: null });
      }
    },
    [opts],
  );

  useEffect(() => {
    void look(start);
  }, [look, start]);

  const cancel = () => onAnswer({ kind: "cancel" });
  const folder = looked?.folder ?? start;
  const final = looked?.check?.final ?? folder;
  const problem = looked?.rule ?? looked?.check?.problem ?? error;
  const whole = !problem ? looked?.check?.wholeDisk ?? null : null;
  const up = parentFolder(folder);
  const upOk = up !== null && systemFolderReason(up) === null;
  const warning = !problem ? looked?.check?.warning ?? null : null;
  const yes = (makeFolder: boolean) => onAnswer({ kind: "yes", chosen: { folder, final, makeFolder, warned: warning !== null } });

  return (
    <Modal title="Is this the right folder?" onClose={cancel} className="fc-window" overTop>
      <p className="fc-lead">{opts.lead ?? "This folder will be used:"}</p>
      <p className="fc-path" data-testid="folder-confirm-path">
        {final}
      </p>
      {looked === null && <p className="muted">Looking at the folder…</p>}
      {problem && (
        <div className="fc-problem" role="alert">
          <TriangleAlert size={22} aria-hidden="true" />
          <span>{problem}</span>
        </div>
      )}
      {whole && (
        <div className="fc-note">
          <span>{whole.words}</span>
        </div>
      )}
      {!problem && !whole && looked?.check?.note && <p className="fc-note">{looked.check.note}</p>}
      {warning && (
        <div className="fc-problem" role="alert">
          <TriangleAlert size={22} aria-hidden="true" />
          <span>{warning}</span>
        </div>
      )}
      <div className="fc-buttons">
        {looked !== null && !problem && !whole && (
          <button className="btn primary fc-big" onClick={() => yes(false)}>
            <FolderCheck size={20} aria-hidden="true" /> {warning ? "Yes, use this folder anyway" : "Yes, use this folder"}
          </button>
        )}
        {looked !== null && whole && (
          <button className="btn primary fc-big" onClick={() => yes(true)}>
            <FolderCheck size={20} aria-hidden="true" /> {whole.makeLabel}
          </button>
        )}
        {up !== null && !whole && (
          <button
            className="btn fc-big"
            onClick={() => (upOk ? void look(up) : setError(systemFolderReason(up)))}
            title={`Use ${up} instead`}
          >
            <CornerLeftUp size={20} aria-hidden="true" /> Up one level
          </button>
        )}
        <button
          className="btn fc-big"
          onClick={() => (canPickAgain ? onAnswer({ kind: "again", from: up ?? folder }) : cancel())}
        >
          <FolderOpen size={20} aria-hidden="true" /> Choose again
        </button>
        <button className="btn fc-big" onClick={cancel}>
          Cancel
        </button>
      </div>
      {up !== null && !whole && <p className="muted fc-up">Up one level: {up}</p>}
    </Modal>
  );
}
