/**
 * Delete marked photos (Ctrl+Delete, the Delete key, Review › Delete marked photos…; Spec 7,
 * Delete marked photos; boards DeleteMarked and DeleteKept): every photo with the red X for a last
 * look, grouped by why it was marked (similar shots, copies, marked with D; CC-012), each with its
 * name, size and the photo kept instead, and the count and size of what goes. Clicking a photo
 * unmarks it: on Delete its red X comes off and it stays in the archive. Delete moves the others to
 * the delete vault (ratings.delete_red_x_photos) with progress, and one Undo brings them all back
 * (vault.restore_deleted_photos). Nothing is erased here.
 *
 * When no photo has the red X but photos are selected (the Delete key), the window offers
 * "Mark these N photos and delete": they get the red X (ratings.toggle_red_x) and then go the same way.
 */
import { Trash2 } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { call, photoImage } from "../api/client";
import type { Failure, PhotoSummary, RedXList, RedXReason } from "../api/types";
import { Modal } from "../components/Dialogs";
import { RedX } from "../components/PhotoCell";
import { EmptyState } from "../review/EmptyState";
import { useNotices } from "../state/notices";
import { MAX_BATCH, chunks, dayWords, failedWords, photoWords, sizeWords } from "./words";

/** The groups of the last look, in the board's order. */
const GROUPS: { reason: RedXReason["reason"]; title: string; line: (r: RedXReason) => string }[] = [
  { reason: "similar", title: "Similar shots you decided on", line: (r) => `Kept “${r.kept_name}” instead` },
  { reason: "copy", title: "Copies of photos you keep", line: (r) => `Copy of “${r.kept_name}”` },
  { reason: "marked", title: "Marked with D in Photo Review", line: (r) => (r.marked ? `Marked ${dayWords(r.marked)}` : "Marked with D") },
];

const STEP = 100;

export function DeleteMarked({ offerIds, onClose, onDone }: {
  /** Selected photos to offer when nothing has the red X (the Delete key); empty for Ctrl+Delete. */
  offerIds: number[];
  onClose: () => void;
  /** Photos moved to or back from the vault: the grid reloads. */
  onDone: () => void;
}) {
  const { notify, fail } = useNotices();
  const [photos, setPhotos] = useState<PhotoSummary[] | null>(null);
  const [reasons, setReasons] = useState<Map<number, RedXReason>>(new Map());
  const [totalBytes, setTotalBytes] = useState(0);
  const [kept, setKept] = useState<Set<number>>(new Set());
  const [progress, setProgress] = useState<{ done: number; total: number } | null>(null);

  useEffect(() => {
    let live = true;
    (async () => {
      const all: PhotoSummary[] = [];
      const why = new Map<number, RedXReason>();
      let cursor: string | null = null;
      for (;;) {
        const r: RedXList = await call("ratings/list_red_x_photos", { cursor, page_size: 500 });
        if (cursor === null && live) setTotalBytes(r.total_bytes);
        all.push(...r.photos.items);
        for (const w of r.reasons ?? []) why.set(w.photo_id, w);
        if (!r.photos.next_cursor || all.length >= MAX_BATCH) break;
        cursor = r.photos.next_cursor;
      }
      if (live) {
        setReasons(why);
        setPhotos(all);
      }
    })().catch((e) => {
      if (!live) return;
      fail(e, "Delete marked photos");
      setPhotos([]);
    });
    return () => {
      live = false;
    };
  }, [fail]);

  const ticked = photos ? photos.filter((p) => !kept.has(p.photo_id)).map((p) => p.photo_id) : [];
  /** The size of what goes: every marked photo's size less the unmarked ones (the total covers every page). */
  const tickedBytes = totalBytes - [...kept].reduce((n, id) => n + (reasons.get(id)?.file_size ?? 0), 0);

  const send = useCallback(
    async (ids: number[], unmark: number[] = []) => {
      const moved: number[] = [];
      const failed: Failure[] = [];
      setProgress({ done: 0, total: ids.length });
      try {
        for (const piece of chunks(unmark, MAX_BATCH)) await call("ratings/toggle_red_x", { photo_ids: piece });
        for (const piece of chunks(ids, STEP)) {
          const r = await call("ratings/delete_red_x_photos", { photo_ids: piece });
          const bad = new Set(r.failed.map((f) => Number(f.id)));
          moved.push(...piece.filter((id) => !bad.has(id)));
          failed.push(...r.failed);
          setProgress((p) => p && { ...p, done: p.done + piece.length });
        }
      } catch (e) {
        fail(e, "Delete marked photos");
      }
      setProgress(null);
      if (moved.length) {
        notify(
          `${photoWords(moved.length)} moved to the delete vault. Nothing was erased: Review › Delete vault brings them back.${unmark.length ? ` ${photoWords(unmark.length)} unmarked and kept.` : ""}${failedWords(failed, "moved")}`,
          failed.length ? "warn" : "done",
          {
            label: "Undo",
            run: () =>
              void Promise.all(chunks(moved, MAX_BATCH).map((piece) => call("vault/restore_deleted_photos", { photo_ids: piece })))
                .then((rs) => {
                  const back = rs.reduce((n, r) => n + r.changed, 0);
                  notify(`${photoWords(back)} brought back from the delete vault.${failedWords(rs.flatMap((r) => r.failed), "brought back")}`, "done");
                  onDone();
                })
                .catch((e) => fail(e, "Undo")),
          },
        );
        onDone();
        onClose();
      } else if (failed.length) {
        notify(`No photo was moved to the delete vault.${failedWords(failed, "moved")}`, "warn");
      }
    },
    [notify, fail, onDone, onClose],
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
      notify(photos.length ? "Every photo is unmarked, so nothing would be deleted. Click a photo to mark it again." : "No photo has the red X. Press D on a photo in the grid to mark it.");
      return;
    }
    void send(ticked, [...kept]);
  }, [progress, photos, ticked, kept, send, notify]);

  const markAndDelete = async () => {
    if (progress) {
      notify("The photos are already being moved to the delete vault; wait for it to finish.");
      return;
    }
    try {
      const r = await call("ratings/toggle_red_x", { photo_ids: offerIds });
      if (r.action !== "added") {
        notify("Those photos had the red X already, so it was taken off again. Nothing was deleted.", "warn");
        onDone();
        return;
      }
    } catch (e) {
      fail(e, "Mark for delete");
      return;
    }
    await send(offerIds);
  };

  // Ctrl+Delete in this window deletes, as the button says.
  const latest = useRef(deleteTicked);
  latest.current = deleteTicked;
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key === "Delete" && (e.ctrlKey || e.metaKey)) {
        e.preventDefault();
        latest.current();
      }
    };
    window.addEventListener("keydown", key, true);
    return () => window.removeEventListener("keydown", key, true);
  }, []);

  const toggle = (id: number) =>
    setKept((k) => {
      const n = new Set(k);
      if (n.has(id)) n.delete(id);
      else n.add(id);
      return n;
    });

  const offering = !!photos && !photos.length && offerIds.length > 0;
  const progressLine = progress && (
    <div className="dl-progress" role="status">
      <span>
        Moving {progress.done.toLocaleString()} of {photoWords(progress.total)} to the delete vault…
      </span>
      <progress max={progress.total} value={progress.done} />
    </div>
  );

  const foot = offering ? (
    <>
      <div className="dl-foot-words">
        {progressLine ?? (
          <span className="muted">They get the red X and move to the delete vault. Nothing is erased: the vault keeps them until you empty it.</span>
        )}
      </div>
      <button className="btn" onClick={onClose}>
        Cancel
      </button>
      <button className="btn dl-danger" onClick={() => void markAndDelete()}>
        {offerIds.length === 1 ? "Mark this photo and delete" : `Mark these ${photoWords(offerIds.length)} and delete`}
      </button>
    </>
  ) : (
    <>
      <div className="dl-foot-words">
        {progressLine ?? (photos && !photos.length ? null : (
          <>
            <div>
              <strong>{photoWords(ticked.length)}</strong> go to the delete vault
              {photos && photos.length > 0 ? ` · ${sizeWords(tickedBytes)}` : ""}
            </div>
            <div className="muted">
              {kept.size > 0 && <span className="dl-kept">{photoWords(kept.size)} unmarked: they stay in the archive. </span>}
              Click a photo to unmark it. Nothing is erased: the vault keeps them until you empty it, and they can be restored.
            </div>
          </>
        ))}
      </div>
      {photos && photos.length > 0 && (
        <button className="btn" onClick={() => setKept(kept.size ? new Set() : new Set(photos.map((p) => p.photo_id)))}>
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
    <Modal title="Delete marked photos" onClose={onClose} className="dl-window" foot={foot} back>
      <p className="dl-sub muted">
        <Trash2 size={14} aria-hidden /> A last look before they go to the delete vault.
      </p>
      {!photos ? (
        <div className="muted">Loading the photos with the red X…</div>
      ) : offering ? (
        <p>
          No photo has the red X yet. You chose {photoWords(offerIds.length)}: mark them for delete and move them to the delete vault now? You can
          bring them back from File › Delete vault, or with Undo.
        </p>
      ) : !photos.length ? (
        <EmptyState
          icon={<Trash2 size={30} strokeWidth={1.6} aria-hidden="true" />}
          title="Nothing is marked for delete"
          actions={
            <button className="btn" onClick={onClose}>
              Back to photos
            </button>
          }
        >
          Press <span className="kbd">D</span> on a photo in Photo Review to give it the red X, or select photos and press <span className="kbd">Delete</span>. Marked
          photos wait here for a last look before they go to the delete vault.
        </EmptyState>
      ) : (
        GROUPS.map((g) => {
          const members = photos.filter((p) => (reasons.get(p.photo_id)?.reason ?? "marked") === g.reason);
          if (!members.length) return null;
          return (
            <section key={g.reason} className="dl-group" aria-label={g.title}>
              <h3 className="dl-group-title">
                {g.title} <span className="muted">{members.length}</span>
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
                        <img src={photoImage(p, "small")} alt="" loading="lazy" />
                        {!keep && <RedX />}
                      </span>
                      <span className="dl-name">
                        <span className={keep ? "dl-keep-word" : "dl-del-word"}>{keep ? "Keep" : "Delete"}</span>
                        <span className="dl-title" title={name}>{name}</span>
                        {why?.file_size != null && <span className="dl-size muted">{sizeWords(why.file_size)}</span>}
                      </span>
                      <span className="dl-why muted" title={why ? g.line(why) : undefined}>
                        {why ? g.line(why) : "Marked with D"}
                      </span>
                    </button>
                  );
                })}
              </div>
            </section>
          );
        })
      )}
    </Modal>
  );
}
