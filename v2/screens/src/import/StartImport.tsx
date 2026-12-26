/**
 * Start an import (Spec 7, Import window): the sources with when each was last imported, how many
 * new photos it has, whose photos it holds (CC-004) and its Wait for my approval tick; What to skip in a box that folds away; and on the
 * right, Ready to import (imports.preview_import, updated as ticks change), Originals: Copy or Move,
 * Speed, and the one button "Import 272 photos" (Ctrl+Enter).
 */
import { shownSkipped } from "./skippedFolders";
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { BookImage, CardSim, Folder, HardDrive, Smartphone, X } from "lucide-react";
import { ApiCallError, call, callAll } from "../api/client";
import type { AlbumClash, ImportPreview, ImportRequest, ImportSource, ImportSpeed, JobStatus, OriginalsMode, SourceKind, StorageRoot } from "../api/types";
import { Modal } from "../components/Dialogs";
import { Section } from "../components/Section";
import { NEW_PERSON, NewPersonField } from "../people/NewPerson";
import { usePeople } from "../people/people";
import { useNotices } from "../state/notices";
import { useLibraryVersion } from "../state/changes";
import { type AfterImport } from "./engine";
import { chooseFolderPath, hasFolderPicker } from "../components/FolderChooser";
import { dayWords, plural, sizeWords } from "./words";
import { windowOver } from "../state/keyScope";
import { useSetupScreen } from "../setup/SetupGate";

/** Files the last import could not import, never counted as new (CC-103): "1 file not imported last time". */
export function notImportedWords(n: number | null | undefined): string {
  if (!n) return "";
  return `${n.toLocaleString()} ${n === 1 ? "file" : "files"} not imported last time`;
}

/** Files the photo filter left out last time, checked again with today's settings (CC-103). */
export function skippedBeforeWords(n: number | null | undefined): string {
  if (!n) return "";
  return `${n.toLocaleString()} skipped last time; checked again with your current settings`;
}

export const ALBUM_HELP =
  "Its folders become one album that opens as the tree it was, and their names become searchable tags. On disk, every photo still goes into the date folders.";

const KIND_WORDS: Record<SourceKind, string> = { card: "Camera card", folder: "Folder", phone: "Phone" };
const KIND_ICON: Record<SourceKind, ReactNode> = {
  card: <CardSim size={16} aria-hidden="true" />,
  folder: <Folder size={16} aria-hidden="true" />,
  phone: <Smartphone size={16} aria-hidden="true" />,
};

export const SPEED_WORDS: Record<ImportSpeed, { name: string; note: string }> = {
  background: { name: "Background", note: "Uses about a quarter of the cores. You will hardly notice it." },
  normal: { name: "Normal", note: "Uses about half of the computer's power, so you can keep working on it." },
  full: { name: "Full", note: "Uses every core but one. The fastest; other work slows down." },
};

const ORIGINALS_WORDS: Record<OriginalsMode, { note: string; foot: string }> = {
  copy: { note: "Originals stay where they are. Delete them yourself when you're ready.", foot: "Originals are copied and left in place." },
  move: {
    note:
      "Each original is deleted only after its copy in the archive has been read back and matches, and nothing is deleted until the whole import has finished. A photo that could not be copied stays where it was. A damaged one is copied exactly as it is and checked, then removed like the others. Locked cards and read-only folders are only copied.",
    foot: "Originals are deleted only after every copy is checked.",
  },
};

interface Props {
  archive: StorageRoot | null;
  /** True when the archive has no disk yet (a first start): there is nowhere to import into. */
  noArchive?: boolean;
  running: JobStatus | null;
  onStarted: (job: JobStatus, after: AfterImport) => void;
  onShowRunning: () => void;
  /** Open Settings › Archive and disks, offered when there is no archive disk to import into. */
  onOpenDisks?: () => void;
  /** Open an import's record in Import history on its Problems list ("Last time: 5 problems · Show them", CC-103). */
  onShowProblems?: (sessionId: string) => void;
}

export function StartImport({ archive, noArchive = false, running, onStarted, onShowRunning, onOpenDisks, onShowProblems }: Props) {
  const setup = useSetupScreen();
  const { notify, fail } = useNotices();
  const [sources, setSources] = useState<ImportSource[] | null>(null);
  const [ticked, setTicked] = useState<Set<number>>(new Set());
  /** The ticks changed here; any other source shows its own starting value, which follows Settings › Features. */
  const [review, setReview] = useState<Map<number, boolean>>(new Map());
  // "Make an album from its folders", per source (CC-064): off until the operator ticks it, then remembered.
  const [makeAlbum, setMakeAlbum] = useState<Map<number, boolean>>(new Map());
  const [renaming, setRenaming] = useState<number | null>(null);
  /** Sources whose album name another album has, where the operator chose to add the photos to that album. */
  const [addTo, setAddTo] = useState<Map<number, number>>(new Map());
  const [reviewFeature, setReviewFeature] = useState<boolean | null>(null);
  const [folderNames, setFolderNames] = useState<string[]>([]);
  const [newName, setNewName] = useState("");
  const [skipVideos, setSkipVideos] = useState(false);
  const [subfolders, setSubfolders] = useState(true);
  const [minKb, setMinKb] = useState<string>("");
  const [originals, setOriginals] = useState<OriginalsMode>("copy");
  const [speed, setSpeed] = useState<ImportSpeed>("normal");
  const [preview, setPreview] = useState<ImportPreview | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [adding, setAdding] = useState<SourceKind | null>(null);
  const [removing, setRemoving] = useState<ImportSource | null>(null);
  const [starting, setStarting] = useState(false);
  const [after, setAfter] = useState<AfterImport>({ findSimilar: true, showPhotos: true });
  const [overnight, setOvernight] = useState(false);
  const { people } = usePeople();
  const [newOwnerFor, setNewOwnerFor] = useState<number | null>(null);

  const loadSources = useCallback(async (tickRoot?: number) => {
    try {
      const list = await callAll<"imports/list_import_sources", ImportSource>("imports/list_import_sources", { page_size: 200 });
      setSources(list);
      setTicked((old) => {
        // A folder just picked is imported on its own: saved sources are looked in only when ticked.
        if (tickRoot !== undefined) return new Set([tickRoot]);
        if (old.size) return new Set([...old].filter((id) => list.some((s) => s.root_id === id)));
        // Opening the window ticks a connected camera card with new photos (the board's banner), or the
        // one source there is. Of several saved folders none is ticked: looking in them is a choice.
        const ready = (s: ImportSource) => s.is_reachable && (s.new_photo_count ?? 0) > 0;
        return new Set(list.filter((s) => ready(s) && (s.kind === "card" || list.length === 1)).map((s) => s.root_id));
      });
    } catch (e) {
      setSources([]);
      fail(e, "Loading the sources");
    }
  }, [fail]);

  // Read on opening, and again when a job ended or a setting changed elsewhere (Settings opens over this view).
  const version = useLibraryVersion("sources", "photos", "settings");
  useEffect(() => void loadSources(), [loadSources, version]);

  const settingsVersion = useLibraryVersion("settings");
  const minBox = useRef<HTMLInputElement>(null);
  /** The smallest size as saved, in KB. */
  const savedKb = useRef("20");
  useEffect(() => {
    call("imports/get_import_settings", {})
      .then((s) => {
        setFolderNames(s.skipped_folder_names);
        if (!settingsVersion) setSpeed(s.import_speed); // a speed chosen here for this import stays
      })
      .catch((e) => fail(e, "Loading the import settings"));
    call("copies/get_photo_filter_settings", {})
      .then((f) => {
        savedKb.current = String(Math.round(f.min_file_size / 1024));
        if (document.activeElement !== minBox.current) setMinKb(savedKb.current);
      })
      .catch(() => !settingsVersion && setMinKb("20"));
    call("settings/get_features", {})
      .then((fs) => {
        const on = fs.find((f) => f.feature === "review_before_archive")?.on ?? false;
        setReviewFeature(on);
        if (!on) setReview(new Map()); // nothing can wait for approval while it is off
      })
      .catch(() => setReviewFeature(null));
  }, [fail, settingsVersion]);

  const request: ImportRequest | null = useMemo(() => {
    if (!sources) return null;
    const kb = minKb.trim() === "" ? null : Number(minKb);
    return {
      sources: sources
        .filter((s) => ticked.has(s.root_id))
        .map((s) => {
          const make = makeAlbum.get(s.root_id) ?? s.make_album ?? false;
          const into = addTo.get(s.root_id);
          return { root_id: s.root_id, review_first: review.get(s.root_id) ?? s.review_first, make_album: make, ...(make && into !== undefined ? { add_to_album: into } : {}) };
        }),
      originals,
      skip_videos: skipVideos,
      include_subfolders: subfolders,
      skip_folder_names: folderNames,
      min_file_size: kb === null || !Number.isFinite(kb) || kb < 0 ? null : Math.round(kb * 1024),
      speed,
    };
  }, [sources, ticked, review, makeAlbum, addTo, originals, skipVideos, subfolders, folderNames, minKb, speed]);

  // Ready to import: ask again shortly after the ticks stop changing.
  const ask = useRef(0);
  useEffect(() => {
    if (!request) return;
    if (!request.sources.length) {
      setPreview(null);
      setPreviewError(null);
      return;
    }
    const n = ++ask.current;
    const timer = setTimeout(() => {
      call("imports/preview_import", { request })
        .then((p) => {
          if (n !== ask.current) return;
          setPreview(p);
          setPreviewError(null);
        })
        .catch((e) => {
          if (n !== ask.current) return;
          setPreview(null);
          setPreviewError(e instanceof ApiCallError ? e.plain : String(e));
        });
    }, 300);
    return () => clearTimeout(timer);
  }, [request, version]);

  /** The size typed is kept for the next import too, as the folder names are. 0 skips none for its size. */
  const saveMinKb = async () => {
    const kb = minKb.trim() === "" ? savedKb.current : String(Number(minKb));
    setMinKb(kb);
    if (kb === savedKb.current) return;
    try {
      const f = await call("copies/update_photo_filter_settings", { changes: { min_file_size: Number(kb) * 1024 } });
      savedKb.current = String(Math.round(f.min_file_size / 1024));
      setMinKb(savedKb.current);
    } catch (e) {
      setMinKb(savedKb.current);
      fail(e, "Skip files smaller than");
    }
  };

  const keepMinKb = useRef(saveMinKb);
  keepMinKb.current = saveMinKb;

  const start = useCallback(async () => {
    if (!request) return;
    if (noArchive) {
      const words = "There is no archive disk yet, so the photos have nowhere to go. Choose where the archive goes first.";
      if (setup) notify("Your folders are not set up yet, so the photos have nowhere to go. Set them up first: it takes one click.", "warn", { label: "Set up my folders…", run: setup.openSetup });
      else if (onOpenDisks) notify(words, "warn", { label: "Open Settings › Archive and disks", run: onOpenDisks });
      else notify(`${words} It is in Settings › Archive and disks.`, "warn");
      return;
    }
    if (!request.sources.length) {
      notify("Tick at least one source to import from.", "warn");
      return;
    }
    if (running) {
      notify("An import is already running. One import runs at a time.", "warn", { label: "Show it", run: onShowRunning });
      return;
    }
    if (starting) return;
    const clash = preview?.sources.find((p) => p.make_album && p.album_clash && !request.sources.some((c) => c.root_id === p.root_id && c.add_to_album === p.album_clash?.album_id));
    if (clash?.album_clash) {
      notify(`An album called ${clash.album_clash.name} already exists. Choose under "Becomes an album": add these photos to it, or choose another name.`, "warn");
      return;
    }
    setStarting(true);
    void keepMinKb.current(); // Ctrl+Enter starts while the box is still open
    try {
      const jobId = await call("imports/start_import", { request });
      onStarted(await call("jobs/get_job", { job_id: jobId }), after);
    } catch (e) {
      const needs = e instanceof ApiCallError && e.code === "PRECONDITION_FAILED" ? e.details.needs : undefined;
      if (needs === "setup" && setup) {
        notify("The import did not start: your folders are not set up yet. Set them up first: it takes one click.", "error", { label: "Set up my folders…", run: setup.openSetup });
      } else if (needs === "archive_folder" && e instanceof ApiCallError) {
        notify(`The import did not start. ${e.plain}.`, "error", onOpenDisks ? { label: "Open Settings › Archive and disks", run: onOpenDisks } : undefined);
      } else if (onOpenDisks && e instanceof ApiCallError && e.code === "PRECONDITION_FAILED" && /archive disk/i.test(e.message)) {
        notify(`The import did not start: ${e.plain}. Add an archive disk, or say where it is on this computer.`, "error", {
          label: "Open Settings › Archive and disks",
          run: onOpenDisks,
        });
      } else fail(e, "The import did not start");
    } finally {
      setStarting(false);
    }
  }, [request, preview, noArchive, running, starting, after, notify, fail, onStarted, onShowRunning, onOpenDisks, setup]);

  const scheduleOvernight = async (time: string) => {
    if (!request) return;
    if (!request.sources.length) {
      notify("Tick at least one source to import from.", "warn");
      return;
    }
    if (!/^\d{2}:\d{2}$/.test(time)) {
      notify("Choose the time to start at first, such as 01:00.", "warn");
      return;
    }
    const [hh, mm] = time.split(":").map(Number);
    const at = new Date();
    if (at.getHours() * 60 + at.getMinutes() >= hh * 60 + mm) at.setDate(at.getDate() + 1);
    const day = (at.getDay() + 6) % 7; // the engine counts Monday as 0
    try {
      await call("utilities/create_schedule", {
        spec: { utility: "import", options: { ...request, speed: "full" }, time_of_day: time, days: [day], day_of_month: null, enabled: true },
      });
      setOvernight(false);
      notify(
        `The import runs at ${time} ${at.getDate() === new Date().getDate() ? "tonight" : `on ${WEEKDAYS[day]}`}, using the whole computer. It runs again each ${WEEKDAYS[day]} until you turn it off in Utilities › Schedules.`,
        "done",
      );
    } catch (e) {
      fail(e, "Run overnight");
    }
  };

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key === "Enter" && !windowOver(null)) {
        e.preventDefault();
        void start();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [start]);

  const tick = (s: ImportSource) => {
    if (!s.is_reachable && !ticked.has(s.root_id)) {
      notify(`${s.name} is not connected to this computer. Connect it, then tick it.`, "warn");
      return;
    }
    setTicked((old) => {
      const next = new Set(old);
      if (next.has(s.root_id)) next.delete(s.root_id);
      else next.add(s.root_id);
      return next;
    });
  };

  const tickReview = (s: ImportSource) => {
    const now = review.get(s.root_id) ?? s.review_first;
    if (!now && reviewFeature === false) {
      notify("Wait for my approval is off. Turn it on in Settings › Features, then tick it here.", "warn", undefined, { key: "feature.review_before_archive" });
      return;
    }
    setReview((old) => new Map(old).set(s.root_id, !now));
  };

  const tickAlbum = (s: ImportSource) => {
    const now = makeAlbum.get(s.root_id) ?? s.make_album ?? false;
    setMakeAlbum((old) => new Map(old).set(s.root_id, !now));
    if (!now && !ticked.has(s.root_id)) notify(`${s.name} is not ticked for this import. Tick it on the left to import from it.`, "info");
  };

  const renameAlbum = async (s: ImportSource, name: string) => {
    setRenaming(null);
    const clean = name.trim();
    if (!clean) {
      notify("Type a name for the album first.", "warn");
      return;
    }
    if (clean === s.name) return;
    try {
      await call("storage/update_storage_root", { root_id: s.root_id, changes: { name: clean } });
      notify(`The album will be called ${clean}. The source has the same name.`, "done");
      await loadSources();
    } catch (e) {
      fail(e, "Renaming the album");
    }
  };

  const saveFolderNames = async (names: string[]) => {
    const before = folderNames;
    setFolderNames(names);
    try {
      setFolderNames(await call("imports/set_skipped_folder_names", { names }));
    } catch (e) {
      setFolderNames(before);
      fail(e, "Folder names to skip");
    }
  };

  const addName = () => {
    const name = newName.trim();
    if (!name) {
      notify("Type a folder name first, such as Thumbnails or thumb*.");
      return;
    }
    if (folderNames.includes(name)) {
      notify(`${name} is already skipped.`);
      return;
    }
    setNewName("");
    void saveFolderNames([...folderNames, name]);
  };

  const addFolder = async (kind: SourceKind) => {
    const pick = hasFolderPicker();
    if (!pick || kind !== "folder") {
      setAdding(kind);
      return;
    }
    try {
      const folder = await chooseFolderPath({ lead: "Photos will be imported from this folder:", title: "Choose a folder to import from" });
      if (folder) await addSource(folder, null, kind);
    } catch (e) {
      fail(e, "Choosing a folder");
    }
  };

  const addSource = async (folder: string, name: string | null, kind: SourceKind): Promise<boolean> => {
    const others = (sources ?? []).length;
    const alone = others ? " Only it is ticked: tick a saved source as well to look for new photos there too." : "";
    try {
      const s = await call("imports/add_import_source", { folder, name, kind });
      notify(`${s.name} added and ticked, ready to import.${alone}`, "done");
      await loadSources(s.root_id);
      return true;
    } catch (e) {
      // The folder is a saved source already: pick it, on its own, instead of failing.
      const saved = e instanceof ApiCallError && e.code === "CONFLICT" && /already a source/i.test(e.message)
        ? sources?.find((x) => x.root_id === Number(e.details.root_id))
        : undefined;
      if (saved) {
        setTicked(new Set([saved.root_id]));
        notify(`${saved.name} is already on the list. It is ticked on its own, ready to import.`, "info");
        return true;
      }
      fail(e, "Adding the source");
      return false;
    }
  };

  const setOwner = async (s: ImportSource, personId: number, known?: string) => {
    try {
      const changed = await call("imports/set_source_owner", { root_id: s.root_id, person_id: personId });
      setSources((list) => list?.map((x) => (x.root_id === s.root_id ? changed : x)) ?? null);
      const name = known ?? people.find((p) => p.person_id === personId)?.name ?? "them";
      notify(`Photos imported from ${s.name} from now on belong to ${name}. Photos already imported keep their owner.`, "done");
    } catch (e) {
      fail(e, `Owner of ${s.name}`);
    }
  };

  const remove = async (s: ImportSource) => {
    setRemoving(null);
    try {
      await call("imports/remove_import_source", { root_id: s.root_id });
      notify(`${s.name} is off the list. Its past imports stay in Import history.`, "done");
      await loadSources();
    } catch (e) {
      fail(e, `Removing ${s.name}`);
    }
  };

  const perSource = new Map((preview?.sources ?? []).map((p) => [p.root_id, p]));
  const card = sources?.find((s) => s.kind === "card" && s.is_reachable && (s.new_photo_count ?? 0) > 0);
  const tickedCount = request?.sources.length ?? 0;
  const toImport = preview?.to_import ?? 0;
  const buttonWords = !tickedCount
    ? "Import photos"
    : preview && toImport === 0
      ? `Check ${plural(tickedCount, "source")} again`
      : `Import ${plural(toImport, "photo")}`;
  const albums = (preview?.sources ?? []).filter((p) => p.new_album);
  const tickedNoReview = (request?.sources ?? []).some((c) => !c.review_first);

  return (
    <div className="iw-split">
      <div className="iw-main">
        <h2 className="iw-title">New import</h2>
        <section className="box open">
          <div className="box-head">
            <span className="box-toggle">Import from</span>
            <span className="spacer" />
            <button className="btn" onClick={() => void addFolder("folder")}>
              <Folder size={14} aria-hidden="true" /> Add folder…
            </button>
            <button className="btn" onClick={() => void addFolder("card")}>
              <CardSim size={14} aria-hidden="true" /> Add camera, card or phone…
            </button>
          </div>
          {card && (
            <div className="iw-banner">
              <CardSim size={14} aria-hidden="true" /> A camera card is connected: <strong>{card.name}</strong>. It is at the top of the list, ready to import.
            </div>
          )}
          <div className="iw-sources-fit">
          <table className="table iw-sources">
            <thead>
              <tr>
                <th aria-label="Import from it" />
                <th>Source</th>
                <th>Last imported</th>
                <th>New since then</th>
                <th>Whose photos</th>
                <th>Wait for my approval</th>
                <th>Becomes an album</th>
                <th aria-label="Remove" />
              </tr>
            </thead>
            <tbody>
              {sources === null && (
                <tr>
                  <td colSpan={8} className="muted">
                    Looking for your sources…
                  </td>
                </tr>
              )}
              {sources?.length === 0 && (
                <tr className="iw-empty-row">
                  <td colSpan={8}>
                    <div className="iw-empty-sources" role="status">
                      <strong>No sources yet</strong>
                      <span className="muted">
                        A source is a folder, camera card or phone your photos come from. Each is remembered, so the next import brings only
                        what is new.
                      </span>
                      <div className="row-gap">
                        <button className="btn primary" onClick={() => void addFolder("folder")}>
                          <Folder size={14} aria-hidden="true" /> Add folder…
                        </button>
                        <button className="btn" onClick={() => void addFolder("card")}>
                          <CardSim size={14} aria-hidden="true" /> Add camera, card or phone…
                        </button>
                      </div>
                    </div>
                  </td>
                </tr>
              )}
              {[...(sources ?? [])]
                .sort((a, b) => Number(b === card) - Number(a === card))
                .map((s) => {
                  const on = ticked.has(s.root_id);
                  const rf = review.get(s.root_id) ?? s.review_first;
                  const ma = makeAlbum.get(s.root_id) ?? s.make_album ?? false;
                  const pv = perSource.get(s.root_id);
                  return (
                    <tr key={s.root_id} className={on ? "" : "dim"}>
                      <td>
                        <input type="checkbox" checked={on} aria-label={`Import from ${s.name}`} onChange={() => tick(s)} />
                      </td>
                      <td>
                        <div className="iw-source">
                          <span className="iw-kind">{KIND_ICON[s.kind]}</span>
                          <div>
                            <strong>{s.name}</strong>
                            <div className="muted small">{s.is_reachable ? KIND_WORDS[s.kind] : `${KIND_WORDS[s.kind]} · not connected`}</div>
                          </div>
                        </div>
                      </td>
                      <td data-label="Last imported">{dayWords(s.last_imported)}</td>
                      <td data-label="New since then">
                        {s.new_photo_count === null ? (
                          <span className="muted">Not connected</span>
                        ) : s.new_photo_count === 0 ? (
                          <span className="muted">Nothing new</span>
                        ) : (
                          <strong>{plural(s.new_photo_count, "new photo")}</strong>
                        )}
                        {pv && pv.already_imported > 0 && <div className="muted small">{pv.already_imported.toLocaleString()} already in the archive</div>}
                        {notImportedWords(pv?.not_imported_before ?? s.not_imported_count) && (
                          <div className="muted small">{notImportedWords(pv?.not_imported_before ?? s.not_imported_count)}</div>
                        )}
                        {skippedBeforeWords(pv?.skipped_before ?? s.skipped_last_time_count) && (
                          <div className="muted small">{skippedBeforeWords(pv?.skipped_before ?? s.skipped_last_time_count)}</div>
                        )}
                        {s.last_problems && s.last_problems.count > 0 && (
                          <div className="small red">
                            Last time: {plural(s.last_problems.count, "problem")} ·{" "}
                            <button className="link small red" onClick={() => s.last_problems && onShowProblems?.(s.last_problems.session_id)}>
                              Show them
                            </button>
                          </div>
                        )}
                      </td>
                      <td data-label="Whose photos">
                        <select
                          className="input"
                          aria-label={`Whose photos ${s.name} holds`}
                          value={s.owner_id}
                          onChange={(e) => (e.target.value === "new" ? setNewOwnerFor(s.root_id) : void setOwner(s, Number(e.target.value)))}
                        >
                          {(people.some((p) => p.person_id === s.owner_id) ? people : [...people, { person_id: s.owner_id, name: `Person ${s.owner_id}` }]).map((p) => (
                            <option key={p.person_id} value={p.person_id}>
                              {p.name}
                            </option>
                          ))}
                          <option value="new">{NEW_PERSON}</option>
                        </select>
                        {newOwnerFor === s.root_id && (
                          <NewPersonField
                            onCancel={() => setNewOwnerFor(null)}
                            onAdded={async (p) => {
                              setNewOwnerFor(null);
                              await setOwner(s, p.person_id, p.name);
                            }}
                          />
                        )}
                      </td>
                      <td data-label="Wait for my approval">
                        <input type="checkbox" checked={rf} aria-label={`Wait for my approval for ${s.name}`} onChange={() => tickReview(s)} />
                      </td>
                      <td data-label="Becomes an album">
                        <AlbumCell
                          source={s}
                          on={ma}
                          folders={pv?.album_folders ?? null}
                          albumName={pv?.album_name ?? s.name}
                          clash={pv?.album_clash ?? null}
                          addingTo={addTo.get(s.root_id) ?? null}
                          onAddTo={(id) => setAddTo((old) => new Map(old).set(s.root_id, id))}
                          renaming={renaming === s.root_id}
                          onTick={() => tickAlbum(s)}
                          onRename={() => setRenaming(s.root_id)}
                          onRenamed={(name) => void renameAlbum(s, name)}
                          onCancelRename={() => setRenaming(null)}
                        />
                      </td>
                      <td>
                        <button className="btn ghost" aria-label={`Remove ${s.name} from the list`} onClick={() => setRemoving(s)}>
                          <X size={16} aria-hidden="true" />
                        </button>
                      </td>
                    </tr>
                  );
                })}
            </tbody>
          </table>
          </div>
          <p className="iw-note">
            Only ticked sources are imported. A folder you add is ticked on its own; tick a saved source as well to look for new photos in it too.
            Ticked sources are checked for new photos only: anything already in the archive is skipped, and its details are added to the photo already there.{" "}
            <strong>Wait for my approval</strong> keeps that source's photos aside until you approve them, with copies and similar shots grouped so you can pick the
            best. It starts as set on the Features page.
          </p>
          <p className="iw-note iw-album-help">
            <BookImage size={16} aria-hidden="true" /> <strong>Make an album from its folders:</strong> {ALBUM_HELP} Each photo is tagged with its folder
            path, such as My Homes|NH. Leave it off for an old archive in date folders, such as 2015 › 06 › 12.
          </p>
        </section>

        <Section
          id="import.skip"
          title="What to skip"
          summary={`${plural(shownSkipped(folderNames).length, "folder name")}${Number(minKb) > 0 ? `, files under ${minKb} KB` : ""}${skipVideos ? ", videos" : ""}`}
        >
          <div className="iw-skip">
            <div>
              <div className="iw-label">Folders with these names</div>
              <div className="chips">
                {shownSkipped(folderNames).map((n) => (
                  <span key={n} className="chip">
                    {n}
                    <button className="chip-x" aria-label={`Stop skipping ${n}`} onClick={() => void saveFolderNames(folderNames.filter((x) => x !== n))}>
                      <X size={16} aria-hidden="true" />
                    </button>
                  </span>
                ))}
              </div>
              <form
                className="row-gap iw-add-name"
                onSubmit={(e) => {
                  e.preventDefault();
                  addName();
                }}
              >
                <input
                  className="input"
                  aria-label="Folder name to skip"
                  placeholder="Folder name, or a pattern such as thumb*"
                  value={newName}
                  onChange={(e) => setNewName(e.target.value)}
                />
                <button className="btn" type="submit">
                  Add
                </button>
              </form>
              <div className="muted small">* stands for any letters, ? for one letter.</div>
            </div>
            <div className="col">
              <div className="iw-label">Files</div>
              <label className="row-gap">
                <input type="checkbox" checked={skipVideos} onChange={(e) => setSkipVideos(e.target.checked)} /> Skip videos{" "}
                <span className="muted">MP4, MOV, AVI and more</span>
              </label>
              <label className="row-gap">
                Skip files smaller than
                <input
                  ref={minBox}
                  className="input num"
                  aria-label="Smallest file size in KB"
                  inputMode="numeric"
                  value={minKb}
                  onChange={(e) => setMinKb(e.target.value.replace(/[^0-9]/g, "").slice(0, 7))}
                  onBlur={() => void saveMinKb()}
                  onKeyDown={(e) => e.key === "Enter" && !e.ctrlKey && !e.metaKey && e.currentTarget.blur()}
                />
                KB
              </label>
              <label className="row-gap">
                <input type="checkbox" checked={subfolders} onChange={(e) => setSubfolders(e.target.checked)} /> Look inside sub-folders
              </label>
              <p className="muted small">
                <strong>Always skipped:</strong> files that aren't photos or videos, such as documents and Thumbs.db, and RAW files until a later version. Each one
                is listed in Import history.
              </p>
            </div>
          </div>
        </Section>

        <section className="box open">
          <div className="box-head">
            <span className="box-toggle">After the import</span>
          </div>
          <div className="col iw-after">
            <label className="row-gap">
              <input type="checkbox" checked={after.findSimilar} onChange={(e) => setAfter((a) => ({ ...a, findSimilar: e.target.checked }))} />
              <span>
                Find similar photos <span className="muted">· for sources without Wait for my approval, in the background after the import</span>
                {after.findSimilar && request && request.sources.length > 0 && !tickedNoReview && (
                  <span className="muted"> (every ticked source waits for your approval, so its similar shots are grouped there instead)</span>
                )}
              </span>
            </label>
            <label className="row-gap">
              <input type="checkbox" checked={after.showPhotos} onChange={(e) => setAfter((a) => ({ ...a, showPhotos: e.target.checked }))} />
              <span>
                Show the new photos in Photos <span className="muted">· as a filter on this import</span>
              </span>
            </label>
          </div>
        </section>
      </div>

      <aside className="iw-right" aria-label="Ready to import">
        <div className="iw-ready">
          {noArchive && (
            <div className="iw-callout iw-callout-block" role="status">
              <HardDrive size={16} aria-hidden="true" />
              <div className="col">
                <strong>{setup ? "Your folders are not set up yet" : "No archive disk yet"}</strong>
                <span className="small">Imported photos are copied to the archive. Choose where the archive goes before the first import.</span>
                {setup ? (
                  <button className="btn primary" onClick={setup.openSetup}>
                    Set up my folders…
                  </button>
                ) : (
                  <button className="btn primary" onClick={() => (onOpenDisks ? onOpenDisks() : notify("Archive disks are in Settings › Archive and disks."))}>
                    + Add an archive disk…
                  </button>
                )}
              </div>
            </div>
          )}
          <div className="muted">Ready to import</div>
          {preview && <div className="iw-big">{toImport.toLocaleString()}</div>}
          <div className={preview ? "muted" : "iw-ready-hint"}>
            {preview
              ? `new ${toImport === 1 ? "photo" : "photos"} from ${plural(tickedCount, "source")}`
              : tickedCount
                ? "Counting…"
                : sources?.length === 0
                  ? "Add a source on the left to see what it holds."
                  : "Tick a source to see what it holds."}
          </div>
          {previewError && (
            <p className="iw-error">
              {previewError}
              {onOpenDisks && /archive disk/i.test(previewError) && (
                <>
                  {" "}
                  <button className="link" onClick={onOpenDisks}>
                    Open Settings › Archive and disks
                  </button>
                </>
              )}
            </p>
          )}
          {preview && (
            <ul className="iw-bullets">
              <li>
                <span className="dot green" />
                <div>
                  <strong>{plural(preview.straight_to_archive, "photo")}</strong> {preview.straight_to_archive === 1 ? "goes" : "go"} straight into the archive
                  <div className="muted small">Any with a doubtful date are flagged in Needs review.</div>
                </div>
              </li>
              <li>
                <span className="dot orange" />
                <div>
                  <strong>{plural(preview.waiting_for_approval, "photo")}</strong> {preview.waiting_for_approval === 1 ? "waits" : "wait"} for your approval
                  <div className="muted small">From sources with Wait for my approval ticked. Copies and similar shots are grouped for you to pick from; all are copied and kept aside first. Keep the originals until you have approved them.</div>
                </div>
              </li>
              <li>
                <span className="dot grey" />
                <div>
                  <strong>{plural(preview.already_imported, "photo")}</strong> already in the archive
                  <div className="muted small">Skipped. Any details they have that the archive lacks are filled in. An estimate until the files are read.</div>
                </div>
              </li>
              {preview.skipped > 0 && (
                <li>
                  <span className="dot grey" />
                  <div>
                    <strong>{plural(preview.skipped, "file")}</strong> skipped
                    <div className="muted small">Not photos or videos{skipVideos ? ", or videos" : ""}. Each is listed in Import history.</div>
                  </div>
                </li>
              )}
            </ul>
          )}
          {albums.length > 0 && (
            <div className="iw-album">
              <div className="muted">New album{albums.length > 1 ? "s" : ""}</div>
              {albums.map((a) => (
                <div key={a.root_id} className="iw-with-icon">
                  <BookImage size={14} aria-hidden="true" /> <strong>{a.new_album}</strong>
                  {a.album_folders > 0 && <span className="muted"> with {plural(a.album_folders, "folder")}</span>}
                </div>
              ))}
              <div className="muted small">{ALBUM_HELP}</div>
            </div>
          )}
          {archive && (
            <div className="muted small iw-disk iw-with-icon">
              <HardDrive size={14} aria-hidden="true" />
              <span>
                {archive.name}
                {archive.free_bytes !== null ? `: ${sizeWords(archive.free_bytes)} free` : ""}
                {preview && preview.bytes > 0 ? `, about ${sizeWords(preview.bytes)} needed` : ""}
              </span>
            </div>
          )}
        </div>
        <div className="iw-choice">
          <div className="iw-label">Originals</div>
          <div className="seg wide" role="radiogroup" aria-label="Originals">
            {(["copy", "move"] as const).map((m) => (
              <button key={m} role="radio" aria-checked={originals === m} className={originals === m ? "on" : ""} onClick={() => setOriginals(m)}>
                {m === "copy" ? "Copy" : "Move"}
              </button>
            ))}
          </div>
          <p className="muted small">{ORIGINALS_WORDS[originals].note}</p>
        </div>
        <div className="iw-choice">
          <div className="row-split">
            <span className="iw-label">Speed</span>
            <button className="link" onClick={() => setOvernight(true)}>
              Run overnight instead…
            </button>
          </div>
          <div className="seg wide" role="radiogroup" aria-label="Speed">
            {(["background", "normal", "full"] as const).map((s) => (
              <button key={s} role="radio" aria-checked={speed === s} className={speed === s ? "on" : ""} onClick={() => setSpeed(s)}>
                {SPEED_WORDS[s].name}
              </button>
            ))}
          </div>
          <p className="muted small">{SPEED_WORDS[speed].note}</p>
        </div>
        <div className="iw-go">
          <button className="btn primary wide" onClick={() => void start()}>
            {starting ? "Starting…" : buttonWords} <span className="kbd">Ctrl+Enter</span>
          </button>
          <p className="muted small center">{ORIGINALS_WORDS[originals].foot}</p>
        </div>
      </aside>

      {overnight && <Overnight ticked={tickedCount} onClose={() => setOvernight(false)} onSchedule={(t) => void scheduleOvernight(t)} />}
      {adding && <AddSource kind={adding} onClose={() => setAdding(null)} onAdd={addSource} />}
      {removing && (
        <Modal
          title={`Take ${removing.name} off the list?`}
          onClose={() => setRemoving(null)}
          foot={
            <>
              <span className="spacer" />
              <button className="btn" onClick={() => setRemoving(null)}>
                Keep it
              </button>
              <button className="btn primary" onClick={() => void remove(removing)}>
                Take it off the list
              </button>
            </>
          }
        >
          <p>Nothing on the disk changes. Its past imports stay in Import history, and you can add it again at any time.</p>
        </Modal>
      )}
    </div>
  );
}

const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

/** Run overnight instead: the same import, at a quiet time, using the whole computer (a schedule, Utilities). */
function Overnight({ ticked, onClose, onSchedule }: { ticked: number; onClose: () => void; onSchedule: (time: string) => void }) {
  const [time, setTime] = useState("01:00");
  return (
    <Modal
      title="Run this import overnight"
      onClose={onClose}
      foot={
        <>
          <span className="spacer" />
          <button className="btn" onClick={onClose}>
            Cancel
          </button>
          <button className="btn primary" onClick={() => onSchedule(time)}>
            Schedule it
          </button>
        </>
      }
    >
      <div className="col iw-form">
        <p>
          The {plural(ticked, "ticked source")}, with these choices, are imported at a quiet time. A scheduled import uses the whole computer, so it is
          done sooner. The computer must be on.
        </p>
        <label className="row-gap">
          Start at
          <input className="input" type="time" aria-label="Start at" value={time} onChange={(e) => setTime(e.target.value)} />
        </label>
        <p className="muted small">It is added to Utilities › Schedules, where you can change it or turn it off.</p>
      </div>
    </Modal>
  );
}

/** The "Becomes an album" cell (CC-064): a big tick box, then the album's name (click it to rename) and its folders. */
function AlbumCell(props: {
  source: ImportSource;
  on: boolean;
  folders: number | null;
  albumName: string;
  clash: AlbumClash | null;
  addingTo: number | null;
  onAddTo: (albumId: number) => void;
  renaming: boolean;
  onTick: () => void;
  onRename: () => void;
  onRenamed: (name: string) => void;
  onCancelRename: () => void;
}) {
  const { source: s, on, folders, renaming, clash, addingTo } = props;
  const asked = on && clash && addingTo !== clash.album_id;
  const [name, setName] = useState(s.name);
  useEffect(() => setName(s.name), [s.name, renaming]);
  return (
    <div className="iw-album-cell">
      <label className="iw-album-tick">
        <input type="checkbox" checked={on} aria-label={`Make an album from the folders of ${s.name}`} onChange={props.onTick} />
        <span>Make an album from its folders</span>
      </label>
      {on &&
        (renaming ? (
          <form
            className="row-gap"
            onSubmit={(e) => {
              e.preventDefault();
              props.onRenamed(name);
            }}
          >
            <input className="input" aria-label={`Album name for ${s.name}`} value={name} autoFocus onChange={(e) => setName(e.target.value)} onKeyDown={(e) => e.key === "Escape" && (e.stopPropagation(), props.onCancelRename())} />
            <button className="btn" type="submit">
              Save
            </button>
          </form>
        ) : (
          <div>
            <button className="link iw-with-icon iw-album-name" title="Click to rename the album" aria-label={`Album name ${props.albumName}, click to rename`} onClick={props.onRename}>
              <BookImage size={16} aria-hidden="true" /> {props.albumName}
            </button>
            {asked && (
              <div className="iw-album-clash" role="alert">
                <strong>An album called {clash.name} already exists.</strong>
                <div className="row-gap">
                  <button className="btn" onClick={() => props.onAddTo(clash.album_id)}>
                    Add these photos to it
                  </button>
                  <button className="btn" onClick={props.onRename}>
                    Choose another name
                  </button>
                </div>
              </div>
            )}
            {on && clash && addingTo === clash.album_id && <div className="muted small">The photos join the album {clash.name}.</div>}
            {folders !== null && <div className="muted small">{folders > 0 ? `with ${plural(folders, "folder")}` : "Its photos are not in folders, so no album is made"}</div>}
          </div>
        ))}
      {!on && <div className="muted small">No album</div>}
    </div>
  );
}

/** Add a source: the desktop's folder picker when there is one, otherwise the folder typed in. */
function AddSource({ kind: firstKind, onClose, onAdd }: { kind: SourceKind; onClose: () => void; onAdd: (folder: string, name: string | null, kind: SourceKind) => Promise<boolean> }) {
  const { notify, fail } = useNotices();
  const [kind, setKind] = useState<SourceKind>(firstKind);
  const [folder, setFolder] = useState("");
  const [name, setName] = useState("");
  const pick = hasFolderPicker();
  const kinds: SourceKind[] = firstKind === "folder" ? ["folder", "card", "phone"] : ["card", "phone", "folder"];

  const choose = async () => {
    if (!pick) {
      notify("Choosing with a window needs the desktop app. Type the folder's full path instead.");
      return;
    }
    try {
      const f = await chooseFolderPath({ lead: "Photos will be imported from this folder:", title: kind === "folder" ? "Choose a folder to import from" : "Choose the card or phone's photo folder" });
      if (f) setFolder(f);
    } catch (e) {
      fail(e, "Choosing a folder");
    }
  };

  const add = async () => {
    if (!folder.trim()) {
      notify(pick ? "Choose the folder first." : "Type the folder's full path first, such as /media/EOS_DIGITAL/DCIM.", "warn");
      return;
    }
    if (await onAdd(folder.trim(), name.trim() || null, kind)) onClose();
  };

  return (
    <Modal
      title="Add a source"
      onClose={onClose}
      foot={
        <>
          <span className="spacer" />
          <button className="btn" onClick={onClose}>
            Cancel
          </button>
          <button className="btn primary" onClick={() => void add()}>
            Add {KIND_WORDS[kind].toLowerCase()}
          </button>
        </>
      }
    >
      <div className="col iw-form">
        <div className="seg" role="radiogroup" aria-label="What it is">
          {kinds.map((k) => (
            <button key={k} role="radio" aria-checked={kind === k} className={kind === k ? "on" : ""} onClick={() => setKind(k)}>
              {KIND_WORDS[k]}
            </button>
          ))}
        </div>
        <label className="col">
          Folder
          <div className="row-gap">
            <input
              className="input wide"
              aria-label="Folder"
              placeholder={pick ? "Choose a folder" : "The full path, such as /media/EOS_DIGITAL/DCIM"}
              value={folder}
              onChange={(e) => setFolder(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") void add();
              }}
            />
            <button className="btn" onClick={() => void choose()}>
              Choose…
            </button>
          </div>
        </label>
        <label className="col">
          <span>
            Name <span className="muted small">(leave empty to use the folder's name; an album made from its folders has this name too)</span>
          </span>
          <input className="input wide" aria-label="Name" value={name} onChange={(e) => setName(e.target.value)} />
        </label>
      </div>
    </Modal>
  );
}
