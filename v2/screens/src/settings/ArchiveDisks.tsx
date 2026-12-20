/**
 * Settings › Archive and disks (Spec 7, Settings; Spec 3, Archive on several disks): every disk
 * the archive uses, with its kind, name, whether this computer knows where it is, its use, free
 * space, fill limit and status. The chosen disk, or the new disk being added, is in the panel on
 * the right. Changes are saved as they are made. A disk's folder is given once per computer
 * (storage.set_root_location) and is never shown back, so the list says only whether it is found.
 *
 * The delete vault and prior revisions (CC-026) are made beside the first archive disk's folder when
 * it is added; their panel shows where they are kept, moves them to another place from now on
 * (PlaceChooser: the app's own named folder inside the place chosen), and tidies a delete vault whose
 * year folders sit straight in a folder chosen before (storage.preview_vault_own_folder, then
 * storage.set_vault_own_folder).
 */
import { useLibraryVersion } from "../state/changes";
import { useCallback, useEffect, useState } from "react";
import { ApiCallError, call, callAll } from "../api/client";
import type { RootKind, SpecialKind, StorageRoot, StorageRootChanges, TidyPreview } from "../api/types";
import { chooseFolderPath, hasFolderPicker } from "../components/FolderChooser";
import { useNotices } from "../state/notices";
import { PlaceChooser } from "./PlaceChooser";
import { useSetupScreen } from "../setup/SetupGate";
import { YourFolders } from "../setup/YourFolders";
import { ADDABLE, KIND_WORDS, folderName, isFilled, isSpecial, spaceWords, statusWords, whereWords, yearsWords } from "./words";

const plain = (e: unknown): string => (e instanceof ApiCallError ? e.plain : e instanceof Error ? e.message : String(e));
const sentence = (s: string): string => (s ? s[0].toUpperCase() + s.slice(1) : s);

type Chosen = { kind: "disk"; rootId: number } | { kind: "add" } | null;

export function ArchiveDisks() {
  const { notify, fail } = useNotices();
  const [roots, setRoots] = useState<StorageRoot[] | null>(null);
  const [chosen, setChosen] = useState<Chosen>(null);
  const [refused, setRefused] = useState<{ rootId: number; folder: string; message: string } | null>(null);

  const load = useCallback(async (): Promise<StorageRoot[]> => {
    try {
      const list = await callAll<"storage/list_storage_roots", StorageRoot>("storage/list_storage_roots", { page_size: 200 });
      setRoots(list);
      return list;
    } catch (e) {
      setRoots([]);
      fail(e, "Loading the disks");
      return [];
    }
  }, [fail]);

  const version = useLibraryVersion("storage", "photos");
  useEffect(() => {
    void load();
  }, [load, version]);

  const setup = useSetupScreen();
  const replace = (r: StorageRoot) => setRoots((list) => (list ?? []).map((x) => (x.root_id === r.root_id ? r : x)));
  const hasArchive = (roots ?? []).some((r) => r.kind === "archive");
  const disk = chosen?.kind === "disk" ? (roots ?? []).find((r) => r.root_id === chosen.rootId) ?? null : null;

  return (
    <div className="st-split">
      <div className="st-main">
        <div className="st-title">
          <div>
            <h2>Archive and disks</h2>
            <p className="muted">
              The archive fills its disks in order, each up to its fill limit, then goes on to the next. You never pick a disk for a photo. Files
              already stored are never moved.
            </p>
          </div>
          <button className={`btn${hasArchive ? "" : " primary"}`} onClick={() => setChosen({ kind: "add" })}>
            ＋ Add a disk…
          </button>
        </div>
        {roots !== null && <YourFolders key={roots.map((r) => `${r.root_id}:${r.status}:${r.located_here}`).join(",")} />}
        {roots === null && <p className="muted">Looking for your disks…</p>}
        {roots !== null && !hasArchive && (
          <div className="st-empty" role="note">
            <strong>No archive disk yet. Add one so imports have somewhere to go.</strong>
            {setup && (
              <button className="btn primary" onClick={setup.openSetup}>
                Set up my folders…
              </button>
            )}
            <button className={`btn${setup ? "" : " primary"}`} onClick={() => setChosen({ kind: "add" })}>
              ＋ Add an archive disk…
            </button>
          </div>
        )}
        {roots !== null && roots.length > 0 && (
          <table className="table st-disks" aria-label="Disks">
            <thead>
              <tr>
                <th>Kind</th>
                <th>Name</th>
                <th>Where it is</th>
                <th>Used and free</th>
                <th>Fills to</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {roots.map((r) => (
                <tr
                  key={r.root_id}
                  className={`st-row${disk?.root_id === r.root_id ? " on" : ""}`}
                  aria-selected={disk?.root_id === r.root_id}
                  onClick={() => setChosen({ kind: "disk", rootId: r.root_id })}
                >
                  <td>
                    {KIND_WORDS[r.kind].name}
                    {isFilled(r.kind) && r.position !== null ? ` ${r.position}` : ""}
                  </td>
                  <td>
                    <button className="link" onClick={() => setChosen({ kind: "disk", rootId: r.root_id })}>
                      {r.name}
                    </button>
                    {yearsWords(r) && <div className="muted small">{yearsWords(r)}</div>}
                  </td>
                  <td className={r.located_here ? "" : "st-amber"}>{whereWords(r)}</td>
                  <td>{spaceWords(r)}</td>
                  <td>{r.fill_limit_pct !== null ? `${r.fill_limit_pct}%` : "—"}</td>
                  <td className={r.located_here ? "" : "st-amber"}>{statusWords(r)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      <aside className="st-right" aria-label="Chosen disk">
        {chosen?.kind === "add" ? (
          <AddDisk
            key="add"
            firstArchive={!hasArchive}
            onAdded={(r, folder, message) => {
              setRoots((list) => [...(list ?? []), r]);
              setRefused(message ? { rootId: r.root_id, folder, message } : null);
              setChosen({ kind: "disk", rootId: r.root_id });
              const firstOne = !hasArchive && r.kind === "archive";
              void load().then((list) => {
                if (message || isSpecial(r.kind)) return;
                const made = firstOne && list.some((x) => x.kind === "delete_vault") && list.some((x) => x.kind === "prior_revision");
                const base = folderName(folder);
                notify(
                  `${r.name} is ready.${r.kind === "archive" ? " Imports go to it." : ""}${
                    made && base
                      ? ` Deleted photos go to “${base} - Delete vault” and prior revisions to “${base} - Prior revisions”, two folders beside it on the same disk. They are listed here.`
                      : ""
                  }`,
                  "done",
                );
              });
            }}
          />
        ) : disk ? (
          <DiskPanel
            key={disk.root_id}
            disk={disk}
            refused={refused?.rootId === disk.root_id ? refused : null}
            onChanged={replace}
            onReload={async () => {
              const list = await load();
              const now = list.find((x) => x.kind === disk.kind && x.status === "active" && x.root_id !== disk.root_id);
              if (isSpecial(disk.kind) && disk.status === "active" && now) setChosen({ kind: "disk", rootId: now.root_id });
            }}
          />
        ) : (
          <p className="muted">Click a disk to change its name, fill limit or order, or to say where it is on this computer.</p>
        )}
      </aside>
    </div>
  );
}

/** A folder from the desktop folder picker, or typed in a browser. */
function FolderField({ value, onChange, label, title }: { value: string; onChange: (v: string) => void; label: string; title: string }) {
  const { fail } = useNotices();
  const pick = hasFolderPicker();
  const choose = async () => {
    if (!pick) return;
    try {
      const folder = await chooseFolderPath({ lead: "This folder will be used:", title });
      if (folder) onChange(folder);
    } catch (e) {
      fail(e, "Choosing a folder");
    }
  };
  return pick ? (
    <div className="st-folder">
      <span className={value ? "mono" : "muted"}>{value || "No folder chosen yet"}</span>
      <button className="btn" onClick={() => void choose()}>
        ▱ Choose folder…
      </button>
    </div>
  ) : (
    <input
      className="input wide"
      aria-label={label}
      placeholder="The full path, such as /media/photos/archive or D:\Archive"
      value={value}
      onChange={(e) => onChange(e.target.value)}
    />
  );
}

function AddDisk({ firstArchive, onAdded }: {
  firstArchive: boolean;
  /** The disk was made; message is why its folder was refused, if it was. */
  onAdded: (r: StorageRoot, folder: string, message: string | null) => void;
}) {
  const [kind, setKind] = useState<RootKind>("archive");
  const { notify } = useNotices();
  const [name, setName] = useState("");
  const [folder, setFolder] = useState("");
  const [fill, setFill] = useState("90");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const add = async () => {
    if (busy) return;
    if (!name.trim()) {
      setError("Give the disk a name first, such as Photos A.");
      return;
    }
    if (!folder.trim()) {
      setError("Choose the folder on this computer where this disk's files go.");
      return;
    }
    const pct = Number(fill);
    if (isFilled(kind) && !(Number.isInteger(pct) && pct >= 1 && pct <= 100)) {
      setError("The fill limit is a whole number from 1 to 100.");
      return;
    }
    setBusy(true);
    setError(null);
    let made: StorageRoot;
    try {
      made = await call("storage/create_storage_root", { spec: { kind, name: name.trim(), ...(isFilled(kind) ? { fill_limit_pct: pct } : {}) } });
    } catch (e) {
      setError(`The disk was not added: ${plain(e)}.`);
      setBusy(false);
      return;
    }
    try {
      onAdded(await call("storage/set_root_location", { root_id: made.root_id, location: folder.trim() }), folder, null);
    } catch (e) {
      onAdded(made, folder, `${made.name} was added, but that folder cannot be used: ${plain(e)}. Choose another folder for it.`);
    }
  };

  return (
    <div className="st-panel">
      <h3>Add a disk</h3>
      {firstArchive && kind === "archive" && <p className="muted small">This is where imported photos will be stored, in year, month and day folders.</p>}
      <fieldset className="st-field">
        <legend>Kind</legend>
        <div className="answers" role="radiogroup" aria-label="Kind of disk">
          {ADDABLE.map((k) => (
            <label key={k} className={`answer${kind === k ? " picked" : ""}`}>
              <input type="radio" name="disk-kind" checked={kind === k} onChange={() => setKind(k)} />
              <span className="answer-text">
                <strong>{KIND_WORDS[k].name}</strong>
                <span className="muted small">{KIND_WORDS[k].note}</span>
              </span>
            </label>
          ))}
        </div>
      </fieldset>
      {isSpecial(kind) ? (
        <div className="st-field">
          <span>Where on this computer</span>
          <p className="muted small">
            Choose a place: the app keeps its own “{KIND_WORDS[kind].name}” folder inside it, so nothing else there gets mixed in. This replaces the one in
            use now; what it already holds stays where it is.
          </p>
          <PlaceChooser
            kind={kind}
            label="Choose a place…"
            onDone={(r, place) => {
              notify(`${KIND_WORDS[kind].name} is now ${place}.`, "done");
              onAdded(r.root, "", null);
            }}
          />
        </div>
      ) : (
        <>
          <label className="st-field">
            <span>Name</span>
            <input className="input wide" aria-label="Disk name" placeholder="Photos A" value={name} onChange={(e) => setName(e.target.value)} />
          </label>
          <div className="st-field">
            <span>Folder on this computer</span>
            <FolderField value={folder} onChange={setFolder} label="Folder on this computer" title="Choose the folder for this disk" />
          </div>
        </>
      )}
      {isFilled(kind) && (
        <label className="st-field">
          <span>Fill up to (%)</span>
          <input className="input num" aria-label="Fill limit" inputMode="numeric" value={fill} onChange={(e) => setFill(e.target.value)} />
        </label>
      )}
      {error && (
        <p className="st-error" role="alert">
          {error}
        </p>
      )}
      {!isSpecial(kind) && (
        <button className="btn primary" onClick={() => void add()}>
          Add the disk
        </button>
      )}
    </div>
  );
}

function DiskPanel({ disk, refused, onChanged, onReload }: {
  disk: StorageRoot;
  refused: { folder: string; message: string } | null;
  onChanged: (r: StorageRoot) => void;
  onReload: () => Promise<void>;
}) {
  const { notify } = useNotices();
  const [name, setName] = useState(disk.name);
  const [fill, setFill] = useState(disk.fill_limit_pct === null ? "" : String(disk.fill_limit_pct));
  const [position, setPosition] = useState(disk.position === null ? "" : String(disk.position));
  const [folder, setFolder] = useState(refused?.folder ?? "");
  const [error, setError] = useState<string | null>(null);
  const [locError, setLocError] = useState<string | null>(refused?.message ?? null);
  const filled = isFilled(disk.kind);
  const made = ADDABLE.includes(disk.kind);

  const change = async (changes: StorageRootChanges, undo: () => void) => {
    setError(null);
    try {
      const r = await call("storage/update_storage_root", { root_id: disk.root_id, changes });
      onChanged(r);
      if ("position" in changes) await onReload();
    } catch (e) {
      undo();
      setError(sentence(plain(e)) + ".");
    }
  };

  const saveName = () => {
    if (name.trim() === disk.name) return;
    if (!name.trim()) {
      setName(disk.name);
      setError("A disk needs a name.");
      return;
    }
    void change({ name: name.trim() }, () => setName(disk.name));
  };

  const saveNumber = (key: "fill_limit_pct" | "position", text: string, reset: () => void) => {
    const now = key === "position" ? disk.position : disk.fill_limit_pct;
    const n = Number(text);
    if (n === now) return;
    if (!Number.isInteger(n) || n < 1 || (key === "fill_limit_pct" && n > 100)) {
      reset();
      setError(key === "position" ? "The order is a whole number from 1." : "The fill limit is a whole number from 1 to 100.");
      return;
    }
    void change({ [key]: n }, reset);
  };

  const locate = async () => {
    if (!folder.trim()) {
      setLocError("Choose the folder on this computer where this disk's files are.");
      return;
    }
    setLocError(null);
    try {
      const r = await call("storage/set_root_location", { root_id: disk.root_id, location: folder.trim() });
      onChanged(r);
      setFolder("");
      notify(`${r.name} is found on this computer.`, "done");
    } catch (e) {
      setLocError(`That folder cannot be used: ${plain(e)}.`);
    }
  };

  const enter = (e: React.KeyboardEvent<HTMLInputElement>) => e.key === "Enter" && e.currentTarget.blur();

  return (
    <div className="st-panel">
      <h3>{disk.name}</h3>
      <p className="muted small">{KIND_WORDS[disk.kind].note}</p>
      <dl className="st-facts">
        <dt>Where it is</dt>
        <dd className={disk.located_here ? "" : "st-amber"}>{whereWords(disk)}</dd>
        <dt>Used and free</dt>
        <dd>{spaceWords(disk)}</dd>
        {yearsWords(disk) && (
          <>
            <dt>Years</dt>
            <dd>{yearsWords(disk)}</dd>
          </>
        )}
        <dt>Status</dt>
        <dd>{statusWords(disk)}</dd>
      </dl>
      {made ? (
        <label className="st-field">
          <span>Name</span>
          <input className="input wide" aria-label="Disk name" value={name} onChange={(e) => setName(e.target.value)} onBlur={saveName} onKeyDown={enter} />
        </label>
      ) : (
        <p className="muted small">This one is changed where it was made.</p>
      )}
      {filled && (
        <>
          <label className="st-field">
            <span>Fill up to (%)</span>
            <input
              className="input num"
              aria-label="Fill limit"
              inputMode="numeric"
              value={fill}
              onChange={(e) => setFill(e.target.value)}
              onBlur={() => saveNumber("fill_limit_pct", fill, () => setFill(String(disk.fill_limit_pct ?? "")))}
              onKeyDown={enter}
            />
          </label>
          <label className="st-field">
            <span>Order (filled first is 1)</span>
            <input
              className="input num"
              aria-label="Fill order"
              inputMode="numeric"
              value={position}
              onChange={(e) => setPosition(e.target.value)}
              onBlur={() => saveNumber("position", position, () => setPosition(String(disk.position ?? "")))}
              onKeyDown={enter}
            />
          </label>
        </>
      )}
      {error && (
        <p className="st-error" role="alert">
          {error}
        </p>
      )}
      {isSpecial(disk.kind) && disk.status === "active" && <SpecialPlace disk={disk} kind={disk.kind as SpecialKind} onReload={onReload} />}
      {made && (
        <div className="st-locate">
          <div className="st-label">{disk.located_here ? "Moved it? Say where it is now" : "Where is this disk on this computer?"}</div>
          <FolderField value={folder} onChange={setFolder} label="Where it is on this computer" title={`Where is ${disk.name} on this computer?`} />
          <button className={`btn${disk.located_here ? "" : " primary"}`} onClick={() => void locate()}>
            Use this folder
          </button>
          {locError && (
            <p className="st-error" role="alert">
              {locError}
            </p>
          )}
        </div>
      )}
    </div>
  );
}

/** The delete vault or prior revisions: where they are kept, moving them on, and tidying a vault into its own folder. */
function SpecialPlace({ disk, kind, onReload }: { disk: StorageRoot; kind: SpecialKind; onReload: () => Promise<void> }) {
  const { notify } = useNotices();
  const [tidy, setTidy] = useState<TidyPreview | null>(null);
  const [tidyError, setTidyError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (kind !== "delete_vault" || !disk.located_here) return;
    let live = true;
    call("storage/preview_vault_own_folder", { root_id: disk.root_id })
      .then((p) => live && setTidy(p))
      .catch(() => live && setTidy(null));
    return () => {
      live = false;
    };
  }, [kind, disk.root_id, disk.located_here]);

  const runTidy = async () => {
    if (!tidy || busy) return;
    setBusy(true);
    setTidyError(null);
    try {
      const done = await call("storage/set_vault_own_folder", { root_id: disk.root_id });
      notify(`${done.files.toLocaleString()} file${done.files === 1 ? "" : "s"} moved into ${done.folder}. Nothing else was touched.`, "done");
      setTidy({ ...done, needed: false });
      await onReload();
    } catch (e) {
      setTidyError(`${sentence(plain(e))}.`);
    } finally {
      setBusy(false);
    }
  };

  const things = kind === "delete_vault" ? "Photos already in the vault stay where they are and can still be brought back." : "Prior revisions already kept stay where they are.";
  return (
    <>
      {tidy && (
        <p className="st-folder-line small">
          Its folder: <span className="mono">{tidy.place}</span>
        </p>
      )}
      {tidy?.needed && (
        <div className="st-tidy" role="group" aria-label="Tidy the delete vault">
          <div className="st-label">Its files sit straight in the folder chosen for it</div>
          <p>
            {tidy.files.toLocaleString()} file{tidy.files === 1 ? "" : "s"} will move into <span className="mono">{tidy.folder}</span>. Nothing else in{" "}
            <span className="mono">{tidy.place}</span> is touched.
            {tidy.missing ? ` ${tidy.missing.toLocaleString()} recorded file${tidy.missing === 1 ? " is" : "s are"} not there and stay as they are.` : ""}
          </p>
          <button className="btn primary" onClick={() => void runTidy()}>
            {busy ? "Tidying…" : "Tidy the delete vault into its own folder"}
          </button>
          {tidyError && (
            <p className="st-error" role="alert">
              {tidyError}
            </p>
          )}
        </div>
      )}
      <div className="st-locate">
        <div className="st-label">Keep {kind === "delete_vault" ? "deleted photos" : "prior revisions"} somewhere else from now on</div>
        <p className="muted small">The app makes its own “{KIND_WORDS[kind].name}” folder in the place you choose. {things}</p>
        <PlaceChooser
          kind={kind}
          label="Choose another place…"
          onDone={(_r, place) => {
            notify(`${KIND_WORDS[kind].name} is now ${place}.`, "done");
            void onReload();
          }}
        />
      </div>
    </>
  );
}
