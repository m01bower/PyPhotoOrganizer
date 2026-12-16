/**
 * Delete marked photos (Ctrl+Delete, the Delete key, Actions › Delete marked photos…; Spec 7,
 * Delete marked photos; boards DeleteMarked and DeleteKept): every photo with the red X in a grid
 * for a last look, with the count and size. Clicking a photo unticks it, so it stays in the archive.
 * Delete moves the ticked photos to the delete vault (ratings.delete_red_x_photos) with progress,
 * and one Undo brings them all back (vault.restore_deleted_photos). Nothing is erased here.
 *
 * When no photo has the red X but photos are selected (the Delete key), the window offers
 * "Mark these N photos and delete": they get the red X (ratings.toggle_red_x) and then go the same way.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { call, photoImage } from "../api/client";
import type { Failure, PhotoSummary, RedXList } from "../api/types";
import { Modal } from "../components/Dialogs";
import { RedX } from "../components/PhotoCell";
import { useNotices } from "../state/notices";
import { MAX_BATCH, chunks, failedWords, photoWords, sizeWords } from "./words";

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
  const [totalBytes, setTotalBytes] = useState(0);
  const [kept, setKept] = useState<Set<number>>(new Set());
  const [progress, setProgress] = useState<{ done: number; total: number } | null>(null);

  useEffect(() => {
    let live = true;
    (async () => {
      const all: PhotoSummary[] = [];
      let cursor: string | null = null;
      for (;;) {
        const r: RedXList = await call("ratings/list_red_x_photos", { cursor, page_size: 500 });
        if (cursor === null && live) setTotalBytes(r.total_bytes);
        all.push(...r.photos.items);
        if (!r.photos.next_cursor || all.length >= MAX_BATCH) break;
        cursor = r.photos.next_cursor;
      }
      if (live) setPhotos(all);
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

  const send = useCallback(
    async (ids: number[]) => {
      const moved: number[] = [];
      const failed: Failure[] = [];
      setProgress({ done: 0, total: ids.length });
      try {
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
          `${photoWords(moved.length)} moved to the delete vault. Nothing was erased: File › Delete vault brings them back.${failedWords(failed, "moved")}`,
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
      notify(photos.length ? "Every photo is unticked, so nothing would be deleted. Click a photo to tick it again." : "No photo has the red X. Press D on a photo in the grid to mark it.");
      return;
    }
    void send(ticked);
  }, [progress, photos, ticked, send, notify]);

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
        {progressLine ?? (
          <>
            <div>
              <strong>{photoWords(ticked.length)}</strong> go to the delete vault
              {photos && photos.length > 0 && kept.size === 0 ? ` · ${sizeWords(totalBytes)}` : ""}
            </div>
            <div className="muted">
              {kept.size > 0 && <span className="dl-kept">{photoWords(kept.size)} unticked: they stay in the archive with their red X. </span>}
              Click a photo to untick it. Nothing is erased: the vault keeps them until you empty it, and they can be restored.
            </div>
          </>
        )}
      </div>
      <button className="btn" onClick={() => setKept(kept.size ? new Set() : new Set(photos?.map((p) => p.photo_id) ?? []))}>
        {kept.size ? "Tick all" : "Untick all"}
      </button>
      <button className="btn dl-danger" onClick={deleteTicked}>
        Delete {photoWords(ticked.length)} <span className="kbd">Ctrl+Del</span>
      </button>
    </>
  );

  return (
    <Modal title="Delete marked photos" onClose={onClose} className="dl-window" foot={foot} back>
      <p className="dl-sub muted">A last look before they go to the delete vault.</p>
      {!photos ? (
        <div className="muted">Loading the photos with the red X…</div>
      ) : offering ? (
        <p>
          No photo has the red X yet. You chose {photoWords(offerIds.length)}: mark them for delete and move them to the delete vault now? You can
          bring them back from File › Delete vault, or with Undo.
        </p>
      ) : !photos.length ? (
        <p>
          No photo has the red X. Press <span className="kbd">D</span> on a photo in the grid to mark it for delete, then come back here, or select photos
          and press <span className="kbd">Delete</span>.
        </p>
      ) : (
        <div className="dl-grid" role="list" aria-label="Marked photos">
          {photos.map((p) => {
            const keep = kept.has(p.photo_id);
            return (
              <button
                key={p.photo_id}
                role="listitem"
                className={`dl-cell${keep ? " keep" : ""}`}
                aria-label={`${p.file_name}: ${keep ? "keep" : "delete"}`}
                aria-pressed={!keep}
                onClick={() => toggle(p.photo_id)}
              >
                <span className="dl-thumb">
                  <img src={photoImage(p, "small")} alt="" loading="lazy" />
                  {!keep && <RedX />}
                </span>
                <span className="dl-name">
                  <span className={keep ? "dl-keep-word" : "dl-del-word"}>{keep ? "Keep" : "Delete"}</span> {p.file_name}
                </span>
              </button>
            );
          })}
        </div>
      )}
    </Modal>
  );
}
