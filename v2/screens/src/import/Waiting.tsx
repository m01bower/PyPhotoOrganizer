/**
 * Waiting for approval (Spec 7, Import window): tabs at the top switch between imports waiting;
 * By date, Similar shots and Copies views; what is selected, with Approve, Correct date and Reject,
 * on the right. Keys: A approves, D rejects, C corrects the date, Space opens the large view,
 * Ctrl+Z and the Undo button take back the newest change, here or elsewhere (the app's undo history); an approval
 * has no undo, and says so instead of taking back something older (CC-089). Approve all Good leaves out photos with similar shots until one is picked.
 */
import { useCallback, useEffect, useMemo, useRef, useState, type MouseEvent } from "react";
import { Calendar, Check, Trash } from "lucide-react";
import { ApiCallError, call, callAll, photoImage } from "../api/client";
import type { CopyGroup, DateUnknown, PhotoSummary, SimilarShotGroup, WaitingImport, WaitingPhoto } from "../api/types";
import { DatePicker, type DatePrecision } from "../components/DatePicker";
import { LargeView } from "../components/LargeView";
import { CompareWindow, sendToDeleteVault } from "../similar/CompareWindow";
import { RedX } from "../components/PhotoCell";
import { parseAnswer, photoDateWords, takenWords } from "../components/IssuesBox";
import { UNKNOWN_CHOICES } from "../api/filters";
import { backFromVaultWords } from "../delete/words";
import { photoStore } from "../state/photoStore";
import { useLibraryChanges } from "../state/changes";
import { useNotices } from "../state/notices";
import { whileChanging } from "../state/pending";
import { useMarks } from "../state/useMarks";
import { jobFailures, usePhotoSummaries, waitForJob } from "./engine";
import { shortFolder } from "./History";
import { dayWords, folderWords, isTyping, levelWords, plural, sizeWords } from "./words";
import { reasonsWords } from "../state/failureWords";
import { keepsOwnKeys, windowOver } from "../state/keyScope";
import { EXPORTED_RESULT, EXPORTED_WHY, KEEP_VERSION, VERSION_FINAL, keepAsNewVersion } from "./exported";

type SubView = "date" | "similar" | "copies";

interface Props {
  onNewImport: () => void;
}

const APPROVED_FINAL = "approved photos are in the archive. Change or delete one there, from Photos.";

export function Waiting({ onNewImport }: Props) {
  const { notify, fail } = useNotices();
  const marks = useMarks();
  const [imports, setImports] = useState<WaitingImport[] | null>(null);
  const [tab, setTab] = useState<string | null>(null);
  const [sub, setSub] = useState<SubView>("date");
  const [photos, setPhotos] = useState<WaitingPhoto[]>([]);
  const [similar, setSimilar] = useState<SimilarShotGroup[] | string>([]);
  const [copies, setCopies] = useState<CopyGroup[]>([]);
  const [archived, setArchived] = useState<CopyGroup[]>([]);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [focus, setFocus] = useState<number | null>(null);
  const [done, setDone] = useState({ approved: 0, rejected: 0 });
  const [busy, setBusy] = useState<string | null>(null);
  const [correcting, setCorrecting] = useState(false);
  const [large, setLarge] = useState<{ ids: number[]; start: number } | null>(null);
  const [compare, setCompare] = useState<number | null>(null);

  const loadImports = useCallback(async () => {
    try {
      const list = await callAll<"archive/list_waiting_imports", WaitingImport>("archive/list_waiting_imports", { page_size: 100 });
      setImports(list);
      setTab((t) => (t && list.some((w) => w.session_id === t) ? t : (list[0]?.session_id ?? null)));
    } catch (e) {
      setImports([]);
      fail(e, "Loading the imports waiting");
    }
  }, [fail]);

  const loadTab = useCallback(async (sid: string) => {
    try {
      const list = await callAll<"archive/list_waiting_photos", WaitingPhoto>("archive/list_waiting_photos", { session_id: sid, page_size: 500 }, 20000);
      photoStore.put(list.map((w) => w.photo));
      setPhotos(list);
    } catch (e) {
      setPhotos([]);
      fail(e, "Loading the photos waiting");
    }
    try {
      const groups = await callAll<"copies/list_import_similar_groups", SimilarShotGroup>("copies/list_import_similar_groups", { session_id: sid, page_size: 200 });
      setSimilar(groups.filter((g) => g.status === "open"));
    } catch (e) {
      setSimilar(e instanceof ApiCallError && e.code === "NOT_AVAILABLE" ? "Similar shots are found only while Similar photos is on in Settings › Features." : e instanceof ApiCallError ? e.plain : String(e));
    }
    try {
      const [inImport, inArchive] = await Promise.all([
        callAll<"copies/list_copy_groups", CopyGroup>("copies/list_copy_groups", { session_id: sid, already_in_archive: false, page_size: 200 }),
        callAll<"copies/list_copy_groups", CopyGroup>("copies/list_copy_groups", { session_id: sid, already_in_archive: true, page_size: 200 }),
      ]);
      setCopies(inImport);
      setArchived(inArchive);
    } catch (e) {
      setCopies([]);
      setArchived([]);
      fail(e, "Loading the copies");
    }
  }, [fail]);

  useEffect(() => {
    void loadImports();
  }, [loadImports]);

  useEffect(() => {
    setSelected(new Set());
    setFocus(null);
    setCorrecting(false);
    if (tab) void loadTab(tab);
  }, [tab, loadTab]);

  const handled = useRef<() => void>(() => undefined);
  const reload = useCallback(async () => {
    handled.current(); // what this screen just did is read here; only later changes call for another read
    await loadImports();
    if (tab) await loadTab(tab);
  }, [loadImports, loadTab, tab]);
  handled.current = useLibraryChanges(["photos"], () => void reload());

  const byId = useMemo(() => new Map(photos.map((w) => [w.photo.photo_id, w])), [photos]);
  const order = useMemo(() => photos.map((w) => w.photo.photo_id), [photos]);
  // A group stays open in the engine after its other shots are rejected here; it is only still to
  // pick while two of its shots are waiting (or one is and one is in the archive).
  const openGroups = useMemo(
    () => (typeof similar === "string" ? [] : similar.filter((g) => g.members.filter((m) => m.in_archive || byId.has(m.photo_id)).length >= 2)),
    [similar, byId],
  );
  const similarCount = useMemo(() => {
    const m = new Map<number, number>();
    for (const g of openGroups) for (const x of g.members) if (byId.has(x.photo_id)) m.set(x.photo_id, g.members.length);
    return m;
  }, [openGroups, byId]);
  const stillToPick = useCallback(
    (w: WaitingPhoto) => (typeof similar === "string" ? w.has_similar : similarCount.has(w.photo.photo_id)),
    [similar, similarCount],
  );
  const extraIds = useMemo(() => {
    const ids = new Set<number>();
    if (typeof similar !== "string") similar.forEach((g) => g.members.forEach((m) => !byId.has(m.photo_id) && ids.add(m.photo_id)));
    [...copies, ...archived].forEach((g) => !byId.has(g.photo_id) && ids.add(g.photo_id));
    return [...ids];
  }, [similar, copies, archived, byId]);
  usePhotoSummaries(extraIds);

  // --- acting -------------------------------------------------------------------------------
  const runBatch = useCallback(
    (kind: "approve" | "reject", ids: number[]): Promise<number[]> => whileChanging(async () => {
      if (!ids.length) {
        notify(kind === "approve" ? "Select the photos to approve first: click one, or a group's Select all." : "Select the photos to reject first.");
        return [];
      }
      if (busy) {
        notify(`Still busy: ${busy}`);
        return [];
      }
      setBusy(kind === "approve" ? `approving ${plural(ids.length, "photo")}` : `rejecting ${plural(ids.length, "photo")}`);
      try {
        const jobId = await call(kind === "approve" ? "archive/approve_waiting_photos" : "archive/reject_waiting_photos", { photo_ids: ids });
        const end = await waitForJob(jobId);
        const changed = Number(end.result?.changed ?? 0);
        const failures = jobFailures(end);
        const failedIds = new Set(((end.result?.failed as { id: number }[] | undefined) ?? []).map((f) => f.id));
        const okIds = ids.filter((id) => !failedIds.has(id));
        setDone((d) => (kind === "approve" ? { ...d, approved: d.approved + changed } : { ...d, rejected: d.rejected + changed }));
        const words =
          kind === "approve"
            ? `${plural(changed, "photo")} approved and filed in the archive.`
            : `${plural(changed, "photo")} rejected: red X, in the delete vault. Undo puts ${changed === 1 ? "it" : "them"} back here.`;
        const bringBack = async () => {
          const r = await call("vault/restore_deleted_photos", { photo_ids: okIds });
          if (!r.changed) throw new Error(r.failed.length ? reasonsWords(r.failed) : "they are no longer in Trash.");
          // never approved, so they wait here again, not in the archive (F1, CC-088)
          setDone((d) => ({ ...d, rejected: Math.max(0, d.rejected - r.waiting) }));
          return backFromVaultWords(r.changed, r.waiting) + (r.failed.length ? ` ${plural(r.failed.length, "photo")} could not be: ${reasonsWords(r.failed)}` : "");
        };
        notify(
          failures.length ? `${words} ${plural(failures.length, "photo")} could not be: ${failures[0]}` : words,
          failures.length ? "warn" : "done",
          changed && kind === "reject" ? { label: "Undo", run: bringBack } : undefined,
          changed && kind === "approve" ? { final: APPROVED_FINAL } : undefined,
        );
        setSelected(new Set());
        await reload();
        return okIds;
      } catch (e) {
        fail(e, kind === "approve" ? "Approve" : "Reject");
        return [];
      } finally {
        setBusy(null);
      }
    }),
    [busy, notify, fail, reload], // eslint-disable-line react-hooks/exhaustive-deps
  );

  const correctDate = useCallback(
    async (ids: number[], text: string, about: DateUnknown | null = null) => {
      const answer = parseAnswer(text);
      if (!answer && !about) {
        notify("Choose the right date first: a day, a month or only a year, or Date unknown.", "warn");
        return;
      }
      try {
        const r = about ? await call("review/set_date_unknown", { photo_ids: ids, about }) : await call("review/set_taken_date", { photo_ids: ids, date: answer! });
        if (!r.changed && r.failed.length) notify(`The date was not changed: ${r.failed[0].reason}`, "warn");
        else if (r.failed.length) notify(`${plural(r.changed, "photo")} moved to the new date; ${plural(r.failed.length, "photo")} not: ${reasonsWords(r.failed)}`, "warn");
        else if (!r.changed) notify("Nothing to change: the date was already that.", "info");
        else
          notify(
            about
              ? `Date unknown, ${UNKNOWN_CHOICES.find((c) => c.about === about)?.words.toLowerCase()}, for ${plural(r.changed, "photo")}. Still waiting for your approval.`
              : `${plural(r.changed, "photo")} moved to ${takenWords({ value: answer!.value, precision: answer!.precision, source: "operator" })}.`,
            "done",
            {
              label: "Undo",
              run: async () => {
                const u = await call("review/undo_last_decision", { photo_ids: ids });
                return `The date of ${plural(u.changed, "photo")} is back as it was.`;
              },
            });
        setCorrecting(false);
        await reload();
      } catch (e) {
        fail(e, "Correct date");
      }
    },
    [notify, fail, reload],
  );

  const approveAllGood = () => {
    const good = photos.filter((w) => w.photo.date_level === 1 && !stillToPick(w)).map((w) => w.photo.photo_id);
    if (!good.length) {
      notify("No Good photos to approve: every photo here needs a look, or has similar shots to pick from first.");
      return;
    }
    void runBatch("approve", good);
  };

  const keepVersion = async (fileId: number, name: string) => {
    try {
      notify(`${name}: ${await keepAsNewVersion(fileId)}`, "done", undefined, { final: VERSION_FINAL });
      if (tab) await loadTab(tab);
    } catch (e) {
      fail(e, name);
    }
  };

  const settleSimilar = async (g: SimilarShotGroup, keep: "sharpest" | "all" | "archived") => {
    const own = g.members.filter((m) => byId.has(m.photo_id)).map((m) => m.photo_id);
    if (keep === "sharpest") {
      if (!g.suggested_photo_id) {
        notify("No sharpest shot was found in this group. Pick the one to keep: select it and press A, and reject the others with X.");
        return;
      }
      const sharpest = g.suggested_photo_id;
      const rest = own.filter((id) => id !== sharpest);
      await runBatch("reject", rest);
      return;
    }
    if (keep === "archived") {
      await runBatch("reject", own);
      return;
    }
    try {
      const r = await call("merge/approve_merge", { kind: "similar_group", target_id: g.group_id, kept_photo_ids: g.members.map((m) => m.photo_id), choices: {} });
      notify(g.looks_like_archived ? "It will be imported as well, beside the one in the archive." : `All ${g.members.length} shots are kept. Approve them when ready.`, "done", {
        label: "Undo",
        run: () => call("merge/undo_merge", { merge_id: r.merge_id }).then(() => "Undone: the shots are a group again."),
      });
      await reload();
    } catch (e) {
      fail(e, "Keep all");
    }
  };

  const keepCopy = async (g: CopyGroup, fileId: number) => {
    try {
      await call("merge/set_kept_copy", { photo_id: g.photo_id, copy_id: fileId });
      notify("That copy is kept now; the others' details are added to it.", "done", undefined, { final: "use Keep this one instead on the other copy." });
      if (tab) await loadTab(tab);
    } catch (e) {
      fail(e, "Keep this one instead");
    }
  };

  // --- selection ------------------------------------------------------------------------------
  const click = (id: number, e: MouseEvent) => {
    setCorrecting(false);
    if (e.shiftKey && focus !== null) {
      const a = order.indexOf(focus);
      const b = order.indexOf(id);
      if (a >= 0 && b >= 0) {
        const [lo, hi] = a < b ? [a, b] : [b, a];
        setSelected(new Set(order.slice(lo, hi + 1)));
        return;
      }
    }
    if (e.ctrlKey || e.metaKey) {
      setSelected((s) => {
        const n = new Set(s);
        if (n.has(id)) n.delete(id);
        else n.add(id);
        return n;
      });
    } else setSelected(new Set([id]));
    setFocus(id);
  };

  const openLarge = useCallback(
    (start?: number, ids?: number[]) => {
      const list = ids ?? (selected.size > 1 ? order.filter((id) => selected.has(id)) : order);
      const first = start ?? focus ?? list[0];
      if (first === undefined) {
        notify("No photos to show.");
        return;
      }
      setLarge({ ids: list.includes(first) ? list : [first, ...list], start: first });
    },
    [selected, order, focus, notify],
  );

  const selectedIds = useMemo(() => order.filter((id) => selected.has(id)).concat([...selected].filter((id) => !byId.has(id))), [order, selected, byId]);
  const waitingSelected = selectedIds.filter((id) => byId.has(id));

  // --- keys -----------------------------------------------------------------------------------
  const keys = useRef({ waitingSelected, large, correcting, order, focus });
  keys.current = { waitingSelected, large, correcting, order, focus };
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const st = keys.current;
      if (st.large || isTyping(e.target) || keepsOwnKeys(e) || windowOver(null)) return;
      const k = e.key.toLowerCase();
      let handled = true;
      if (e.ctrlKey || e.metaKey || e.altKey) handled = false;
      else if (k === "a") void runBatch("approve", st.waitingSelected);
      // the keys of the photo grid (CC-071): X rejects (as X marks to delete), D corrects the date
      else if (k === "x") void runBatch("reject", st.waitingSelected);
      else if (k === "d") {
        if (!st.waitingSelected.length) notify("Select the photos whose date you want to correct first.");
        else setCorrecting(true);
      } else if (e.key === " ") openLarge();
      else if (e.key === "Escape") {
        setSelected(new Set());
        setCorrecting(false);
      } else if (e.key === "ArrowRight" || e.key === "ArrowLeft") {
        const at = st.focus === null ? -1 : st.order.indexOf(st.focus);
        const next = st.order[Math.max(0, Math.min(st.order.length - 1, at + (e.key === "ArrowRight" ? 1 : -1)))];
        if (next !== undefined) {
          setSelected(new Set([next]));
          setFocus(next);
        }
      } else handled = false;
      if (handled) e.preventDefault();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [runBatch, openLarge, notify]);

  // --- drawing --------------------------------------------------------------------------------
  if (imports === null) return <div className="iw-main muted">Looking for imports waiting…</div>;
  if (!imports.length || !tab) {
    return (
      <div className="iw-main iw-empty">
        <h2 className="iw-title">Nothing is waiting for approval</h2>
        <p className="muted">Photos wait here when <strong>Wait for my approval</strong> is ticked for their source. Approved ones go into the archive; rejected ones to the delete vault.</p>
        <button className="btn" onClick={onNewImport}>
          New import
        </button>
      </div>
    );
  }

  const current = imports.find((w) => w.session_id === tab)!;
  const folders = groupByFolder(photos);
  const good = photos.filter((w) => w.photo.date_level === 1 && !stillToPick(w)).length;
  const similarGroups = openGroups;

  return (
    <div className="iw-split">
      <div className="iw-main iw-waiting">
        <div className="row-split">
          <h2 className="iw-title">Waiting for approval</h2>
          <div className="row-gap" role="tablist" aria-label="Imports waiting">
            {imports.map((w) => (
              <button key={w.session_id} role="tab" aria-selected={w.session_id === tab} className={`iw-pill${w.session_id === tab ? " on" : ""}`} onClick={() => setTab(w.session_id)}>
                {w.source_name ?? "Import"} <span className="iw-badge amber">{w.waiting}</span>
              </button>
            ))}
          </div>
        </div>
        <p className="muted iw-lead">
          Imported {dayWords(current.started)}
          {current.source_name ? ` from ${current.source_name}` : ""}.{" "}
          {sub === "date"
            ? "These photos are copied and kept aside. Nothing reaches the archive until you approve it, so keep the originals until then."
            : "Copies and similar shots are grouped so you can pick the best before anything reaches the archive."}
        </p>
        <div className="row-split">
          <div className="seg" role="tablist" aria-label="Views">
            <button role="tab" aria-selected={sub === "date"} className={sub === "date" ? "on" : ""} onClick={() => setSub("date")}>
              By date <span className="muted">{plural(photos.length, "photo")}</span>
            </button>
            <button role="tab" aria-selected={sub === "similar"} className={sub === "similar" ? "on" : ""} onClick={() => setSub("similar")}>
              Similar shots <span className="muted">{typeof similar === "string" ? "off" : `${plural(similarGroups.length, "group")} to pick`}</span>
            </button>
            <button role="tab" aria-selected={sub === "copies"} className={sub === "copies" ? "on" : ""} onClick={() => setSub("copies")}>
              Copies <span className="muted">{plural(copies.length, "copy", "copies")}{archived.length ? `, ${archived.length} in the archive` : ""}</span>
            </button>
          </div>
          {sub === "date" ? (
            good > 0 ? (
              <button className="btn" onClick={approveAllGood}>
                <span className="iw-level l1">1</span> {good === 1 ? "Approve the 1 Good photo" : `Approve all ${good.toLocaleString()} Good photos`}
              </button>
            ) : (
              <span className="muted">No Good photos to approve at once: each one here needs a look first.</span>
            )
          ) : sub === "similar" ? (
            <span className="muted">Pick in each group. Nothing is chosen for you.</span>
          ) : null}
        </div>

        <div className="iw-scroll">
          {sub === "date" &&
            folders.map(([folder, list]) => (
              <section key={folder} className="iw-group" aria-label={folderWords(folder)}>
                <div className="row-split">
                  <div>
                    <strong>{folderWords(folder)}</strong> <span className="muted">{plural(list.length, "photo")} · folder {folder}</span>
                  </div>
                  <button
                    className="link"
                    onClick={() => {
                      setSelected(new Set(list.map((w) => w.photo.photo_id)));
                      setFocus(list[0].photo.photo_id);
                    }}
                  >
                    Select all
                  </button>
                </div>
                <div className="iw-thumbs" role="grid" aria-label={`Photos for ${folderWords(folder)}`}>
                  {list.map((w) => (
                    <Thumb
                      key={w.photo.photo_id}
                      photo={w.photo}
                      selected={selected.has(w.photo.photo_id)}
                      similar={similarCount.get(w.photo.photo_id)}
                      onClick={click}
                      onOpen={(id) => openLarge(id)}
                    />
                  ))}
                </div>
              </section>
            ))}
          {sub === "date" && !photos.length && <p className="muted">No photos of this import are waiting any more.</p>}

          {sub === "similar" && typeof similar === "string" && <p className="muted">{similar}</p>}
          {sub === "similar" && typeof similar !== "string" && !similarGroups.length && <p className="muted">No similar shots to pick from in this import.</p>}
          {sub === "similar" &&
            similarGroups.map((g) => (
              <section key={g.group_id} className="iw-group" aria-label={g.looks_like_archived ? "Looks like one in the archive" : `${g.members.length} similar shots`}>
                <div className="row-split">
                  <div>
                    <strong>{g.looks_like_archived ? "Looks like one in the archive" : `${g.members.length} similar shots`}</strong>{" "}
                    <span className="muted">{g.looks_like_archived ? archivedWords(g) : similarWhen(g, byId)}</span>
                  </div>
                  <div className="row-gap">
                    {g.looks_like_archived ? (
                      <>
                        <button className="btn" onClick={() => void settleSimilar(g, "archived")}>
                          Don't import it
                        </button>
                        <button className="btn" onClick={() => void settleSimilar(g, "all")}>
                          Import it as well
                        </button>
                      </>
                    ) : (
                      <>
                        <button className="btn" onClick={() => void settleSimilar(g, "sharpest")}>
                          Keep only the sharpest
                        </button>
                        <button className="btn" onClick={() => void settleSimilar(g, "all")}>
                          Keep all
                        </button>
                      </>
                    )}
                    <button className="link" onClick={() => setCompare(g.group_id)}>
                      Side by side
                    </button>
                  </div>
                </div>
                <div className="iw-thumbs small" role="grid" aria-label="Shots">
                  {shotOrder(g, byId).map((m) => (
                    <Thumb
                      key={m.photo_id}
                      photo={byId.get(m.photo_id)?.photo ?? photoStore.get(m.photo_id)}
                      photoId={m.photo_id}
                      selected={selected.has(m.photo_id)}
                      tag={m.in_archive ? "Archive" : m.photo_id === g.suggested_photo_id && !g.looks_like_archived ? "Sharpest" : undefined}
                      noLevel
                      onClick={click}
                      onOpen={(id) => openLarge(id, g.members.map((x) => x.photo_id))}
                    />
                  ))}
                </div>
              </section>
            ))}

          {sub === "copies" && (
            <>
              <section className="box open">
                <div className="box-head">
                  <span className="box-toggle">Copies in this import</span>
                  <span className="box-summary">
                    {plural(copies.length, "photo")} found more than once. The best of each is kept; the others aren't copied, and their details are added to the kept one.
                  </span>
                </div>
                <div className="box-body iw-copies">
                  {!copies.length && <p className="muted">No file was found twice in this import.</p>}
                  {copies.map((g) => (
                    <div key={g.photo_id} className="iw-copy-row">
                      {g.members.map((m) => (
                        <div key={m.file_id} className="iw-copy">
                          <div className="iw-thumb">{photoStore.get(g.photo_id) && <img src={photoImage(photoStore.get(g.photo_id)!, "small")} alt="" />}</div>
                          <div className="col">
                            <strong>{m.file_name}</strong>
                            <span className="muted small" title={m.original_folder}>
                              {shortFolder(m.original_folder)}
                              {m.file_size ? ` · ${sizeWords(m.file_size)}` : ""}
                            </span>
                            {m.is_kept ? (
                              <span className="green small">Kept: {g.why.replace(/^Kept:\s*/, "")}</span>
                            ) : (
                              <span className="small">
                                Not copied{" "}
                                <button className="link" onClick={() => void keepCopy(g, m.file_id)}>
                                  Keep this one instead
                                </button>
                              </span>
                            )}
                          </div>
                        </div>
                      ))}
                    </div>
                  ))}
                </div>
              </section>
              <section className="box open">
                <div className="box-head">
                  <span className="box-toggle">Already in the archive</span>
                  <span className="box-summary">{plural(archived.length, "photo")}, the same pictures or copies exported from this library. Not imported again; any details they had that the archive lacked were filled in.</span>
                </div>
                <div className="box-body iw-thumbs">
                  {!archived.length && <p className="muted">None of this import's photos was already in the archive.</p>}
                  {archived.map((g) => {
                    const p = photoStore.get(g.photo_id);
                    const mine = g.members.find((m) => m.session_id === tab) ?? g.members[0];
                    return (
                      <div key={g.photo_id} className="iw-archived">
                        <Thumb photo={p} photoId={g.photo_id} selected={false} noLevel onClick={() => undefined} onOpen={(id) => openLarge(id, [id])} />
                        <div className="small">{mine?.file_name}</div>
                        <div className="muted small">{p?.taken ? `In ${takenWords(p.taken)}` : "In the archive"}</div>
                        {mine?.exported && <div className="small iw-exported">{EXPORTED_RESULT[mine.exported]}</div>}
                        {mine?.exported === "edited_elsewhere" && (
                          <button className="btn" title={EXPORTED_WHY.edited_elsewhere} onClick={() => void keepVersion(mine.file_id, mine.file_name)}>
                            {KEEP_VERSION}
                          </button>
                        )}
                      </div>
                    );
                  })}
                </div>
              </section>
            </>
          )}
        </div>
        <footer className="iw-foot">
          <strong>{plural(current.waiting, "photo")}</strong> waiting <span className="muted">· {plural(done.approved, "photo")} approved · {plural(done.rejected, "photo")} rejected</span>
          {busy && <span className="muted"> · {busy}…</span>}
        </footer>
      </div>

      <aside className="iw-right" aria-label="Selected">
        <Chosen
          ids={selectedIds}
          waiting={byId}
          groups={openGroups}
          onShowSimilar={() => setSub("similar")}
          correcting={correcting}
          onCorrect={() => (waitingSelected.length ? setCorrecting(true) : notify("Photos in the archive are corrected from the Photos tab."))}
          onCorrected={(text, about) => void correctDate(waitingSelected, text, about)}
          onCancelCorrect={() => setCorrecting(false)}
          onApprove={() => void runBatch("approve", waitingSelected)}
          onReject={() => void runBatch("reject", waitingSelected)}
          onOpen={(id) => openLarge(id)}
        />
      </aside>
      {compare !== null && (
        <CompareWindow
          targetId={compare}
          subtitle="Similar shots in this import"
          onClose={() => setCompare(null)}
          onFinished={() => {
            setCompare(null);
            void reload();
          }}
          onOpenLarge={(ids, start) => setLarge({ ids, start })}
          onDeleteAll={async (photos) => {
            // every shot marked to delete: waiting ones are rejected (Ctrl+Z here brings them back), archived ones deleted
            const waiting = photos.filter((p) => byId.has(p.photo_id)).map((p) => p.photo_id);
            const archived = photos.filter((p) => !byId.has(p.photo_id));
            if (waiting.length) await runBatch("reject", waiting);
            return archived.length ? sendToDeleteVault(archived) : null;
          }}
        />
      )}
      {large && (
        <LargeView
          ids={large.ids}
          startId={large.start}
          marks={marks}
          onChanged={() => undefined}
          onClose={(last) => {
            setLarge(null);
            if (byId.has(last)) {
              setSelected(new Set([last]));
              setFocus(last);
            }
          }}
        />
      )}
    </div>
  );
}

function groupByFolder(photos: WaitingPhoto[]): [string, WaitingPhoto[]][] {
  const m = new Map<string, WaitingPhoto[]>();
  for (const w of photos) {
    const list = m.get(w.date_folder) ?? [];
    list.push(w);
    m.set(w.date_folder, list);
  }
  // Dated folders in order, "No date" (0000/00/00) last.
  return [...m.entries()].sort(([a], [b]) => (a.startsWith("0000") ? 1 : 0) - (b.startsWith("0000") ? 1 : 0) || a.localeCompare(b));
}

/** A group's shots in the order they were taken; a photo already in the archive first. */
function shotOrder(g: SimilarShotGroup, byId: Map<number, WaitingPhoto>): SimilarShotGroup["members"] {
  const when = (id: number) => byId.get(id)?.photo.taken?.value ?? photoStore.get(id)?.taken?.value ?? "";
  return [...g.members].sort((a, b) => Number(b.in_archive) - Number(a.in_archive) || when(a.photo_id).localeCompare(when(b.photo_id)) || a.photo_id - b.photo_id);
}

/** "13 Dec 2026, 16:40:02 to 16:40:09 · a burst", or "…, within 6 seconds" for shots further apart. */
export function similarWhen(g: SimilarShotGroup, byId: Map<number, WaitingPhoto>): string {
  const times = g.members.map((m) => byId.get(m.photo_id)?.photo.taken?.value).filter((t): t is string => !!t).sort();
  if (!times.length) return "";
  const first = takenWords({ value: times[0], precision: "time", source: "camera" });
  if (times.length === 1 || times[0] === times[times.length - 1]) return first;
  const secs = Math.round((new Date(times[times.length - 1]).getTime() - new Date(times[0]).getTime()) / 1000);
  if (!Number.isFinite(secs) || secs < 0) return first;
  if (times.length >= 5 && secs <= times.length * 2) {
    const day = takenWords({ value: times[0].slice(0, 10), precision: "day", source: "camera" });
    return `${day}, ${times[0].slice(11, 19)} to ${times[times.length - 1].slice(11, 19)} · a burst`;
  }
  return `${first}, within ${plural(secs, "second")}`;
}

/** "A smaller copy of IMG_4410.HEIC, probably sent by a phone": a re-sent copy of an archived photo. */
function archivedWords(g: SimilarShotGroup): string {
  const old = g.members.find((m) => m.in_archive);
  return old ? `A smaller copy of ${old.file_name}, probably sent on by a phone or a messaging app` : "";
}

function Thumb({
  photo,
  photoId,
  selected,
  similar,
  tag,
  noLevel = false,
  onClick,
  onOpen,
}: {
  photo: PhotoSummary | undefined;
  photoId?: number;
  selected: boolean;
  similar?: number;
  tag?: string;
  /** Leave out the date level (the Similar shots view picks by sharpness, not date). */
  noLevel?: boolean;
  onClick: (id: number, e: MouseEvent) => void;
  onOpen: (id: number) => void;
}) {
  const id = photo?.photo_id ?? photoId!;
  const level = photo?.date_level ?? null;
  return (
    <div
      className={`iw-thumb cell${selected ? " selected" : ""}${tag === "Archive" ? " archive" : ""}`}
      role="gridcell"
      aria-selected={selected}
      aria-label={photo ? `${photo.file_name}, ${levelWords(level)}` : `Photo ${id}`}
      onClick={(e) => onClick(id, e)}
      onDoubleClick={() => onOpen(id)}
    >
      {photo && <img src={photoImage(photo, "small")} alt="" loading="lazy" draggable={false} />}
      {photo?.red_x && <RedX />}
      {level && !noLevel ? <span className={`iw-level corner-tl l${level}`}>{level}</span> : null}
      {tag && <span className="badge iw-tag">{tag}</span>}
      {similar && similar > 1 ? <span className="badge iw-corner">Similar ×{similar}</span> : null}
    </div>
  );
}

function Chosen({
  ids,
  waiting,
  groups,
  onShowSimilar,
  correcting,
  onCorrect,
  onCorrected,
  onCancelCorrect,
  onApprove,
  onReject,
  onOpen,
}: {
  ids: number[];
  waiting: Map<number, WaitingPhoto>;
  groups: SimilarShotGroup[];
  onShowSimilar: () => void;
  correcting: boolean;
  onCorrect: () => void;
  /** The right date, or (about) that nobody knows it. */
  onCorrected: (text: string, about: DateUnknown | null) => void;
  onCancelCorrect: () => void;
  onApprove: () => void;
  onReject: () => void;
  onOpen: (id: number) => void;
}) {
  // The right date, from the shared date picker: "YYYY-MM-DD", "YYYY-MM" or "YYYY", or "" until one is chosen.
  const [text, setText] = useState("");
  const [unit, setUnit] = useState<DatePrecision>("day");
  const [unknown, setUnknown] = useState<DateUnknown | null>(null);
  useEffect(() => {
    setText("");
    setUnknown(null);
  }, [ids.join(",")]); // eslint-disable-line react-hooks/exhaustive-deps

  if (!ids.length) {
    return (
      <div className="col iw-chosen">
        <strong>Nothing selected</strong>
        <p className="muted small">Click a photo, or a group's Select all. Approved photos go into the archive. Rejected ones go to the delete vault; brought back from there, they wait here again.</p>
        <dl className="iw-keys">
          {[
            ["A", "Approve"],
            ["X", "Reject"],
            ["D", "Correct date"],
            ["Space", "Large view"],
            ["Ctrl+Z", "Undo"],
          ].map(([k, w]) => (
            <div key={k}>
              <dt className="kbd big">{k}</dt>
              <dd>{w}</dd>
            </div>
          ))}
        </dl>
      </div>
    );
  }

  const one = ids.length === 1 ? waiting.get(ids[0]) : undefined;
  const archivedOnly = ids.every((id) => !waiting.has(id));
  const p = one?.photo ?? (ids.length === 1 ? photoStore.get(ids[0]) : undefined);
  const n = ids.filter((id) => waiting.has(id)).length;
  // "no date" from the engine is the same news as the level's "No idea": say it once (not "4 July 2018 · No idea · no date")
  const noDate = !p?.date_unknown && one?.reason === "no date";
  const limit = p?.taken?.is_limit && !p.date_unknown ? { ...p.taken, precision: p.taken.precision === "time" ? ("day" as const) : p.taken.precision } : null;

  return (
    <div className="col iw-chosen">
      {ids.length === 1 && p && (
        <button className="preview" aria-label="Open the large view" onClick={() => onOpen(p.photo_id)}>
          <img src={photoImage(p, "medium")} alt={p.file_name} />
        </button>
      )}
      {ids.length === 1 && p ? (
        <>
          <strong>{p.file_name}</strong>
          {one && one.new_file_name !== p.file_name && <span className="muted small">Goes in as {one.new_file_name}</span>}
          <div className="row-gap">
            {p.date_level ? <span className={`iw-level l${p.date_level}`}>{p.date_level}</span> : null}
            {/* a date that is only a limit is not the photo's date: it is never shown as one (CC-084) */}
            <strong>{limit || noDate ? "No date yet" : photoDateWords(p)}</strong>
            {!limit && !noDate && <span className="muted">{levelWords(p.date_level)}</span>}
          </div>
          {limit && <p className="small">Nothing says when it was taken. The file is from {takenWords(limit)}, so it was taken then or before.</p>}
          {noDate && !limit && <p className="small">Nothing says when it was taken{p.taken ? `. The best guess is ${takenWords(p.taken)}` : ""}.</p>}
          {one?.reason && !limit && !noDate && <p className="small">{one.reason}</p>}
          {one && shotWords(p.photo_id, groups, waiting) && (
            <button className="link small left" onClick={onShowSimilar}>
              {shotWords(p.photo_id, groups, waiting)}
            </button>
          )}
          <dl className="facts">
            {one && (
              <>
                <dt>Now</dt>
                <dd>Copied, and kept aside until you approve it</dd>
              </>
            )}
            <dt>Goes to</dt>
            <dd>{one ? `${one.date_folder} in the archive` : "Already in the archive"}</dd>
            {one && (
              <>
                <dt>Album</dt>
                <dd>{one.album ?? "No album"}</dd>
              </>
            )}
          </dl>
        </>
      ) : (
        <strong>{plural(ids.length, "photo")} selected</strong>
      )}
      {archivedOnly ? (
        <p className="muted small">This photo is already in the archive. Change it from the Photos tab.</p>
      ) : (
        <>
          <button className="btn primary wide" onClick={onApprove}>
            <Check size={15} aria-hidden="true" /> Approve{ids.length > 1 ? ` ${plural(n, "photo")}` : ""} <span className="kbd">A</span>
          </button>
          <div className="row-gap iw-two">
            <button className="btn" onClick={onCorrect}>
              <Calendar size={14} aria-hidden="true" /> Correct date <span className="kbd">D</span>
            </button>
            <button className="btn danger" onClick={onReject}>
              <Trash size={14} aria-hidden="true" /> Reject <span className="kbd">X</span>
            </button>
          </div>
          {correcting && (
            <div className="col iw-correct" role="group" aria-label="Correct date">
              <span className="small">The right date: a day, a month or only a year. Nobody knows? Choose Date unknown.</span>
              <DatePicker
                label="The right date"
                precision={unit}
                value={text}
                near={p?.taken?.value}
                autoFocus
                onChange={(v, u) => {
                  setText(v);
                  setUnit(u);
                }}
                onSubmit={() => onCorrected(text, unknown)}
                onCancel={onCancelCorrect}
                unknown={unknown}
                onUnknown={setUnknown}
              />
              <div className="row-gap">
                <button className="btn primary" type="button" onClick={() => onCorrected(text, unknown)}>
                  {unknown ? "Date unknown" : "Use this date"}{n > 1 ? ` for ${plural(n, "photo")}` : ""}
                </button>
                <button className="btn ghost" type="button" onClick={onCancelCorrect}>
                  Cancel
                </button>
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}

/** "Similar shot 6 of 10, the sharpest": where a waiting photo sits in its group of similar shots. */
export function shotWords(id: number, groups: SimilarShotGroup[], waiting: Map<number, WaitingPhoto>): string {
  const g = groups.find((x) => x.members.some((m) => m.photo_id === id));
  if (!g) return "";
  if (g.looks_like_archived) return "Looks like one in the archive: decide in Similar shots";
  const order = shotOrder(g, waiting);
  const at = order.findIndex((m) => m.photo_id === id) + 1;
  return `Similar shot ${at} of ${order.length}${g.suggested_photo_id === id ? ", the sharpest" : ""}`;
}
