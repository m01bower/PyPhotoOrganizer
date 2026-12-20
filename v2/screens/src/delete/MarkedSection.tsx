/**
 * Trash, section 1: "Marked to delete" (Spec 7, Delete marked photos; boards DeleteMarked and
 * DeleteKept; D-46): every photo with the red X for a last look, grouped by why it was marked
 * (similar shots, copies, marked with D; CC-012), each with its name, size and the photo kept
 * instead, and the count and size of what goes. These are NOT deleted yet. Clicking a photo unmarks
 * it: on Delete its red X comes off and it stays in the archive. Delete moves the others to the
 * delete vault (ratings.delete_red_x_photos) with progress; the Trash window stays open and they
 * show in section 2. One Undo brings them all back (vault.restore_deleted_photos).
 *
 * When no photo has the red X but photos are selected (the Delete key), the section offers
 * "Mark these N photos and delete": they get the red X (ratings.toggle_red_x) and go the same way.
 *
 * Before anything moves, the delete vault is made ready (storage.get_root_in_use, CC-026): an archive
 * without one gets it beside the archive folder, and the operator is told where once, with a link to
 * Settings › Archive and disks. When it cannot be made there, the section asks where deleted photos go
 * ("Choose where deleted photos go…") and carries on once a place is chosen. Never a dead end.
 *
 * Everything shown comes from the engine and is loaded again whenever `token` changes, so the
 * section always shows what a reopen would show.
 *
 * Its actions go into Trash's pinned bar (`bar`) while it is the section in view, so Delete N photos
 * is always on screen however many photos are marked; the "where deleted photos go" question goes
 * right above the bar (`ask`). When `collapsed`, a long list shows its first rows and "Show all N".
 */
import { Trash2 } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { ApiCallError, call } from "../api/client";
import { Thumb } from "../components/Thumb";
import type { Failure, PhotoSummary, RedXList, RedXReason } from "../api/types";
import { RedX } from "../components/PhotoCell";
import { PlaceChooser } from "../settings/PlaceChooser";
import { useNotices } from "../state/notices";
import { changesSettled, inTurn } from "../state/pending";
import { photoStore } from "../state/photoStore";
import { MAX_BATCH, chunks, dayWords, failedWords, photoWords, sizeWords } from "./words";
import { windowOver } from "../state/keyScope";

/** The groups of the last look, in the board's order. */
const GROUPS: { reason: RedXReason["reason"]; title: string; line: (r: RedXReason) => string }[] = [
  { reason: "similar", title: "Similar shots you decided on", line: (r) => `Kept “${r.kept_name}” instead` },
  { reason: "copy", title: "Copies of photos you keep", line: (r) => `Copy of “${r.kept_name}”` },
  { reason: "marked", title: "Marked with X in Photos", line: (r) => (r.marked ? `Marked ${dayWords(r.marked)}` : "Marked with X") },
];

const STEP = 100;

/** Photos shown while the section is collapsed: two rows of the grid. */
export const MARKED_FEW = 12;

/** Settings › Archive and disks, where the delete vault is shown and moved. */
const openDisks = () => window.dispatchEvent(new CustomEvent("pyphoto:menu", { detail: "settings.disks" }));

/** The "tidy the vault into its own folder" line is shown once per session. */
let toldUntidy = false;

/** Why the delete vault is not ready, and what to do: choose a place, or say where the vault is. */
type NoVault = { needs: "choose_folder" | "locate"; rootId: number | null; why: string };

export function MarkedSection({ offerIds, token, keepTicks = false, onChanged, onMoved, onLoaded, collapsed = false, bar: barSlot = null, ask = null, onCount }: {
  /** Selected photos to offer when nothing has the red X (the Delete key); empty otherwise. */
  offerIds: number[];
  /** Changes after every action in either section: everything is loaded again from the engine. */
  token: number;
  /** This load follows a change made elsewhere: the ticks stay as they are. */
  keepTicks?: boolean;
  /** Photos were marked, unmarked, moved or brought back: both sections and the grid reload. */
  onChanged: () => void;
  /** Photos went to the delete vault: show section 2, where they now are. */
  onMoved: () => void;
  /** The photos have loaded (again). */
  onLoaded?: () => void;
  /** Show only the first rows of a long list, with "Show all N" (Trash opened at the vault). */
  collapsed?: boolean;
  /** Trash's pinned action bar while this section is the one in view; null otherwise. */
  bar?: HTMLElement | null;
  /** Right above the pinned bar: where the "where deleted photos go" question shows. */
  ask?: HTMLElement | null;
  /** How many photos are marked (null while loading), for the bar's switch. */
  onCount?: (n: number | null) => void;
}) {
  const { notify, fail } = useNotices();
  const [photos, setPhotos] = useState<PhotoSummary[] | null>(null);
  const [reasons, setReasons] = useState<Map<number, RedXReason>>(new Map());
  /** The size of what goes: the photos still marked. */
  const [totalBytes, setTotalBytes] = useState(0);
  const [kept, setKept] = useState<Set<number>>(new Set());
  const [progress, setProgress] = useState<{ done: number; total: number } | null>(null);
  const [noVault, setNoVault] = useState<NoVault | null>(null);
  /** The selected photos offered by the Delete key; used once, then the section shows what the engine has. */
  const [offer, setOffer] = useState<number[]>(offerIds);
  /** What Delete was doing when the vault was not ready: run again once a place is chosen. */
  const waiting = useRef<(() => void) | null>(null);
  const [all, setAll] = useState(!collapsed);
  const shown = useRef({ photos: [] as PhotoSummary[], kept, reasons });
  shown.current = { photos: photos ?? [], kept, reasons };

  /** The delete vault is ready, made beside the archive when there was none; false when the operator must choose. */
  const vaultReady = useCallback(
    async (retry: () => void): Promise<boolean> => {
      try {
        const r = await call("storage/get_root_in_use", { kind: "delete_vault" });
        if (r.created)
          notify(`Deleted photos now go to a new folder named “${r.folder_name ?? r.root.name}”, beside your archive folder on the same disk.`, "info", {
            label: "Change it in Settings › Archive and disks",
            run: openDisks,
          }, { attention: true });
        else if (r.untidy && !toldUntidy) {
          toldUntidy = true;
          notify("The delete vault keeps its year folders straight in the folder chosen for it.", "info", { label: "Tidy it into its own folder…", run: openDisks });
        }
        return true;
      } catch (e) {
        const err = e instanceof ApiCallError && e.code === "PRECONDITION_FAILED" ? e : null;
        const needs = err?.details.needs;
        if (err && (needs === "choose_folder" || needs === "locate")) {
          waiting.current = retry;
          setNoVault({ needs, rootId: typeof err.details.root_id === "number" ? err.details.root_id : null, why: err.plain });
        } else fail(e, "Delete");
        return false;
      }
    },
    [notify, fail],
  );

  const placeChosen = (where: string) => {
    setNoVault(null);
    notify(`Deleted photos now go to ${where}. Change it in Settings › Archive and disks.`, "done", { label: "Open Settings › Archive and disks", run: openDisks }, { attention: true });
    const again = waiting.current;
    waiting.current = null;
    again?.();
  };

  useEffect(() => {
    let live = true;
    (async () => {
      const all: PhotoSummary[] = [];
      const why = new Map<number, RedXReason>();
      let cursor: string | null = null;
      let bytes = 0;
      await changesSettled(); // an unmark still being saved is in this list, not in the one before it
      for (;;) {
        const r: RedXList = await call("ratings/list_red_x_photos", { cursor, page_size: 500 });
        if (cursor === null) bytes = r.total_bytes;
        all.push(...r.photos.items);
        for (const w of r.reasons ?? []) why.set(w.photo_id, w);
        if (!r.photos.next_cursor || all.length >= MAX_BATCH) break;
        cursor = r.photos.next_cursor;
      }
      if (live) {
        // Photos unmarked here have no red X any more, so the engine no longer lists them: they stay in view as "Keep"
        // until Trash closes or something is deleted, to mark again with one click.
        const marked = new Set(all.map((p) => p.photo_id));
        const unmarked = keepTicks ? shown.current.photos.filter((p) => shown.current.kept.has(p.photo_id) && !marked.has(p.photo_id)) : [];
        unmarked.forEach((p) => shown.current.reasons.has(p.photo_id) && why.set(p.photo_id, shown.current.reasons.get(p.photo_id)!));
        const was = new Map(shown.current.photos.map((p, i) => [p.photo_id, i]));
        const place = (p: PhotoSummary) => was.get(p.photo_id) ?? Infinity;
        setTotalBytes(bytes);
        setReasons(why);
        setKept(new Set(unmarked.map((p) => p.photo_id)));
        setPhotos(unmarked.length ? [...all, ...unmarked].sort((a, b) => (place(a) === place(b) ? 0 : place(a) - place(b))) : all);
        onLoaded?.();
      }
    })().catch((e) => {
      if (!live) return;
      fail(e, "Marked to delete");
      setPhotos([]);
      onLoaded?.();
    });
    return () => {
      live = false;
    };
  }, [fail, token]); // eslint-disable-line react-hooks/exhaustive-deps -- onLoaded is read when the list arrives

  useEffect(() => onCount?.(photos ? photos.length : null), [photos, onCount]);

  const ticked = photos ? photos.filter((p) => !kept.has(p.photo_id)).map((p) => p.photo_id) : [];
  const send = useCallback(
    async (ids: number[], undoMark?: () => Promise<unknown>) => {
      const unmarked = shown.current.kept.size;
      const moved: number[] = [];
      const failed: Failure[] = [];
      setProgress({ done: 0, total: ids.length });
      await changesSettled(); // a photo marked again a moment ago must have its red X before it can go
      try {
        for (const piece of chunks(ids, STEP)) {
          const r = await call("ratings/delete_red_x_photos", { photo_ids: piece });
          const bad = new Set(r.failed.map((f) => Number(f.id)));
          moved.push(...piece.filter((id) => !bad.has(id)));
          failed.push(...r.failed);
          setProgress((p) => p && { ...p, done: p.done + piece.length });
        }
      } catch (e) {
        fail(e, "Delete");
      }
      setProgress(null);
      setOffer([]);
      onChanged();
      if (moved.length) {
        notify(
          `${photoWords(moved.length)} moved to the delete vault, shown below under “In the delete vault”. Nothing was erased: Restore brings them back.${unmarked ? ` ${photoWords(unmarked)} unmarked and kept.` : ""}${failedWords(failed, "moved", ids.length)}`,
          failed.length ? "warn" : "done",
          {
            label: "Undo",
            run: () =>
              Promise.all(chunks(moved, MAX_BATCH).map((piece) => call("vault/restore_deleted_photos", { photo_ids: piece, keep_red_x: true })))
                .then(async (rs) => {
                  await undoMark?.();
                  const back = rs.reduce((n, r) => n + r.changed, 0);
                  onChanged();
                  return `${photoWords(back)} brought back from the delete vault.${failedWords(rs.flatMap((r) => r.failed), "brought back", moved.length)}`;
                }),
          },
        );
        onMoved();
      } else if (failed.length) {
        notify(`No photo was moved to the delete vault.${failedWords(failed, "moved", ids.length)}`, "warn");
      }
    },
    [notify, fail, onChanged, onMoved],
  );

  const deleteTicked = useCallback(() => {
    if (progress) {
      notify("The photos are already being moved to the delete vault; wait for it to finish.");
      return;
    }
    if (!photos) {
      notify("The marked photos are still loading.");
      return;
    }
    if (!ticked.length) {
      notify(photos.length ? "Every photo is unmarked, so nothing would be deleted. Click a photo to mark it again." : "No photo has the red X. Press X on a photo in the grid to mark it.");
      return;
    }
    const ids = ticked;
    void vaultReady(() => void send(ids)).then((ok) => {
      if (ok) void send(ids);
    });
  }, [progress, photos, ticked, send, notify, vaultReady]);

  const markAndDelete = async () => {
    if (progress) {
      notify("The photos are already being moved to the delete vault; wait for it to finish.");
      return;
    }
    if (!(await vaultReady(() => void markAndDelete()))) return;
    try {
      const r = await call("ratings/toggle_red_x", { photo_ids: offer });
      if (r.action !== "added") {
        notify("Those photos had the red X already, so it was taken off again. Nothing was deleted.", "warn");
        setOffer([]);
        onChanged();
        return;
      }
    } catch (e) {
      fail(e, "Red X");
      return;
    }
    await send(offer, () => call("ratings/undo_last_apply", {})); // marked by this same click: Undo takes the X off too
  };

  // Ctrl+Delete in the Trash window deletes the marked photos, as the button says.
  const latest = useRef(deleteTicked);
  latest.current = deleteTicked;
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key === "Delete" && (e.ctrlKey || e.metaKey) && !windowOver(".dl-window")) {
        e.preventDefault();
        latest.current();
      }
    };
    window.addEventListener("keydown", key, true);
    return () => window.removeEventListener("keydown", key, true);
  }, []);

  /** Take the red X off these photos, or put it back on: saved at once, as X in the grid is, so it is still so when
   * Trash is opened again (it was only kept until Trash closed, then every photo was marked again). */
  const setMark = (ids: number[], on: boolean) => {
    if (!ids.length) return;
    const put = (marked: boolean) => {
      setKept((k) => {
        const n = new Set(k);
        ids.forEach((id) => (marked ? n.delete(id) : n.add(id)));
        return n;
      });
      const bytes = ids.reduce((n, id) => n + (shown.current.reasons.get(id)?.file_size ?? 0), 0);
      setTotalBytes((t) => Math.max(0, t + (marked ? bytes : -bytes)));
      photoStore.patch(ids, (p) => ({ ...p, red_x: marked }));
    };
    put(on); // at once on the screen; put back when the engine says no
    void inTurn(async () => {
      try {
        const r = await call("ratings/toggle_red_x", { photo_ids: ids });
        if ((r.action === "added") !== on) {
          // another window had done it already: the toggle turned it round, so it is taken back
          await call("ratings/undo_last_apply", {});
          return;
        }
        notify(`${on ? "Marked" : "Unmarked"} ${photoWords(r.changed)}${on ? " to delete again" : ": not to be deleted"}.`, "done", {
          label: "Undo",
          run: () => call("ratings/undo_last_apply", {}).then(() => put(!on)),
        });
      } catch (e) {
        put(!on);
        fail(e, on ? "Mark again" : "Unmark");
      }
    });
  };
  const toggle = (id: number) => setMark([id], kept.has(id));

  /** The groups in the board's order; collapsed, only the first MARKED_FEW photos across them. */
  const groupsShown = () => {
    let left = all ? Infinity : MARKED_FEW;
    const out: { g: (typeof GROUPS)[number]; members: PhotoSummary[]; count: number }[] = [];
    for (const g of GROUPS) {
      const members = (photos ?? []).filter((p) => (reasons.get(p.photo_id)?.reason ?? "marked") === g.reason);
      if (!members.length || left <= 0) continue;
      out.push({ g, members: members.slice(0, left), count: members.length });
      left -= members.length;
    }
    return out;
  };

  const offering = !!photos && !photos.length && offer.length > 0;
  const progressLine = progress && (
    <div className="dl-progress" role="status">
      <span>
        Moving {progress.done.toLocaleString()} of {photoWords(progress.total)} to the delete vault…
      </span>
      <progress max={progress.total} value={progress.done} />
    </div>
  );

  const bar = offering ? (
    <>
      <div className="dl-foot-words">
        {progressLine ?? <span className="muted">They get the red X and move to the delete vault, where you can bring them back until you erase them.</span>}
      </div>
      <button className="btn" onClick={() => setOffer([])}>
        Not now
      </button>
      <button className="btn dl-danger" onClick={() => void markAndDelete()}>
        {offer.length === 1 ? "Mark this photo and delete" : `Mark these ${photoWords(offer.length)} and delete`}
      </button>
    </>
  ) : !photos ? (
    <div className="dl-foot-words muted">Loading the photos with the red X…</div>
  ) : !photos.length ? (
    <div className="dl-foot-words">
      <span className="muted">
        Nothing is marked to delete. Press <span className="kbd">X</span> on a photo in the grid to give it the red X.
      </span>
    </div>
  ) : (
    <>
      <div className="dl-foot-words">
        {progressLine ?? (
          <>
            <div>
              <strong>{photoWords(ticked.length)}</strong> will go to the delete vault
              {photos && photos.length > 0 ? ` · ${sizeWords(totalBytes)}` : ""}
            </div>
            <div className="muted">
              {kept.size > 0 && <span className="dl-kept">{photoWords(kept.size)} unmarked: they stay in the archive. </span>}
              Click a photo to unmark it. Nothing is erased: the vault keeps them until you erase them, and they can be restored.
            </div>
          </>
        )}
      </div>
      {photos && photos.length > 0 && (
        <button className="btn" onClick={() => (kept.size ? setMark([...kept], true) : setMark(photos.map((p) => p.photo_id), false))}>
          {kept.size ? "Mark all again" : "Unmark all"}
        </button>
      )}
      {photos && !ticked.length ? (
        <span className="dl-nothing">Nothing marked</span>
      ) : (
        <button className="btn dl-danger" onClick={deleteTicked}>
          Delete {photoWords(ticked.length)} <span className="kbd">Ctrl+Del</span>
        </button>
      )}
    </>
  );

  return (
    <section className="dl-section" aria-labelledby="dl-marked-title">
      <h2 className="dl-section-title" id="dl-marked-title">
        <Trash2 size={15} aria-hidden /> Marked to delete
        <span className="muted dl-section-sub">
          {photos?.length ? `${photoWords(photos.length)} · not deleted yet: a last look before they go to the delete vault` : "not deleted yet: a last look before they go to the delete vault"}
        </span>
      </h2>
      {noVault && (ask ? createPortal(<NoVaultPanel noVault={noVault} onReady={placeChosen} />, ask) : <NoVaultPanel noVault={noVault} onReady={placeChosen} />)}
      {!photos ? (
        <div className="muted">Loading the photos with the red X…</div>
      ) : offering ? (
        <p>
          No photo has the red X yet. You chose {photoWords(offer.length)}: mark them to delete and move them to the delete vault now? You can bring them back
          from the delete vault below, or with Undo.
        </p>
      ) : !photos.length ? (
        <p className="dl-none" role="status" aria-label="Nothing is marked to delete">
          <strong>Nothing is marked to delete.</strong>{" "}
          <span className="muted">
            Press <span className="kbd">X</span> on a photo to give it the red X, or select photos and press <span className="kbd">Delete</span>. Marked photos wait
            here for a last look before they go to the delete vault.
          </span>
        </p>
      ) : (
        <>
          {groupsShown().map(({ g, members, count }) => (
            <section key={g.reason} className="dl-group" aria-label={g.title}>
              <h3 className="dl-group-title">
                {g.title} <span className="muted">{count}</span>
              </h3>
              <div className="dl-grid" role="list" aria-label={g.title}>
                {members.map((p) => {
                  const keep = kept.has(p.photo_id);
                  const why = reasons.get(p.photo_id);
                  const name = why?.title || p.file_name;
                  return (
                    <button
                      key={p.photo_id}
                      role="listitem"
                      className={`dl-cell${keep ? " keep" : ""}`}
                      aria-label={`${name}: ${keep ? "keep" : "delete"}`}
                      aria-pressed={!keep}
                      onClick={() => toggle(p.photo_id)}
                    >
                      <span className="dl-thumb">
                        <Thumb photo={p} size="small" loading="lazy" />
                        {!keep && <RedX />}
                      </span>
                      <span className="dl-name">
                        <span className={keep ? "dl-keep-word" : "dl-del-word"}>{keep ? "Keep" : "Delete"}</span>
                        <span className="dl-title" title={name}>{name}</span>
                        {why?.file_size != null && <span className="dl-size muted">{sizeWords(why.file_size)}</span>}
                      </span>
                      <span className="dl-why muted" title={why ? g.line(why) : undefined}>
                        {why ? g.line(why) : "Marked with X"}
                      </span>
                    </button>
                  );
                })}
              </div>
            </section>
          ))}
          {!all && photos.length > MARKED_FEW && (
            <button className="btn dl-show-all" onClick={() => setAll(true)}>
              Show all {photoWords(photos.length)}
            </button>
          )}
        </>
      )}
      {barSlot && createPortal(bar, barSlot)}
    </section>
  );
}

/** The delete vault cannot be made or used: say why and let the operator choose a place (or say where it is). */
function NoVaultPanel({ noVault, onReady }: { noVault: NoVault; onReady: (where: string) => void }) {
  const [folder, setFolder] = useState("");
  const [error, setError] = useState<string | null>(null);
  const why = noVault.why ? noVault.why[0].toUpperCase() + noVault.why.slice(1) : "";
  const locate = async () => {
    if (!folder.trim() || noVault.rootId === null) {
      setError("Type the full path of the delete vault's folder first.");
      return;
    }
    try {
      await call("storage/set_root_location", { root_id: noVault.rootId, location: folder.trim() });
      onReady(folder.trim());
    } catch (e) {
      setError(`That folder cannot be used: ${e instanceof ApiCallError ? e.plain : String(e)}.`);
    }
  };
  return (
    <div className="dl-novault" role="alert">
      <strong>Deleted photos need a place to go before they can be moved.</strong>
      <p className="muted">{why}. Nothing has been moved or marked yet.</p>
      {noVault.needs === "locate" && (
        <div className="st-place">
          <input className="input wide" aria-label="Where the delete vault is" placeholder="The full path of the delete vault's folder" value={folder} onChange={(e) => setFolder(e.target.value)} />
          <button className="btn" onClick={() => void locate()}>
            Say where the delete vault is
          </button>
          {error && (
            <p className="st-error" role="alert">
              {error}
            </p>
          )}
          <p className="muted small">Or start a new delete vault somewhere else:</p>
        </div>
      )}
      <PlaceChooser kind="delete_vault" label="Choose where deleted photos go…" onDone={(_r, place) => onReady(place)} />
    </div>
  );
}
