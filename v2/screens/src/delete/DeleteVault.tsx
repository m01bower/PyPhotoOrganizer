/**
 * The delete vault (File › Delete vault; Spec 7, Delete marked photos; board DeleteVault): every
 * photo in the vault with why and when it was deleted. Restore brings ticked photos back to their
 * date folders with their albums, tags and marks (vault.restore_deleted_photos). Erasing removes
 * files for good but keeps their records, marked purged: "Erase N files for good…" and
 * "Empty the vault…" each ask twice on screen, never in a browser dialog, then run the engine's
 * purge job with progress (vault.start_purge_deleted_photos, vault.start_purge_vault).
 */
import { Archive, RotateCcw, Trash2 } from "lucide-react";
import { EmptyState } from "../review/EmptyState";
import { useCallback, useEffect, useRef, useState } from "react";
import { call, photoImage } from "../api/client";
import type { DeletedPhoto, JobStatus, Page } from "../api/types";
import { Modal } from "../components/Dialogs";
import { useNotices } from "../state/notices";
import { MAX_BATCH, REASON_WORDS, chunks, dayWords, failedWords, fileWords, photoWords, sizeWords } from "./words";

const POLL_MS = 400;

type Confirm = null | { kind: "selected"; ids: number[]; bytes: number } | { kind: "all"; files: number; bytes: number; oldest: string | null };

export function DeleteVault({ onClose, onChanged }: { onClose: () => void; onChanged: () => void }) {
  const { notify, fail } = useNotices();
  const [rows, setRows] = useState<DeletedPhoto[] | null>(null);
  const [ticked, setTicked] = useState<Set<number>>(new Set());
  const [confirm, setConfirm] = useState<Confirm>(null);
  const [job, setJob] = useState<JobStatus | null>(null);
  const [token, setToken] = useState(0);
  const timer = useRef<ReturnType<typeof setTimeout>>();

  useEffect(() => {
    let live = true;
    (async () => {
      const all: DeletedPhoto[] = [];
      let cursor: string | null = null;
      for (;;) {
        const p: Page<DeletedPhoto> = await call("vault/list_deleted_photos", { cursor, page_size: 500 });
        all.push(...p.items);
        if (!p.next_cursor || all.length >= MAX_BATCH) break;
        cursor = p.next_cursor;
      }
      if (live) setRows(all);
    })().catch((e) => {
      if (!live) return;
      fail(e, "The delete vault");
      setRows([]);
    });
    return () => {
      live = false;
    };
  }, [fail, token]);

  useEffect(() => () => clearTimeout(timer.current), []);

  const reload = () => {
    setTicked(new Set());
    setToken((t) => t + 1);
  };

  const restorable = rows?.filter((r) => !r.purged) ?? [];
  const restorableBytes = restorable.reduce((n, r) => n + r.file_size, 0);
  const tickedRows = restorable.filter((r) => ticked.has(r.photo.photo_id));
  const running = !!job && (job.state === "queued" || job.state === "running" || job.state === "cancelling");

  const finished = useCallback(
    (j: JobStatus) => {
      const result = (j.result ?? {}) as { changed?: number; failed?: { id: number; code: string; reason: string }[]; bytes_freed?: number };
      if (j.state === "succeeded") {
        const failed = result.failed ?? [];
        notify(
          `${fileWords(result.changed ?? 0)} erased for good, ${sizeWords(result.bytes_freed ?? 0)} freed. Their records stay, marked as erased.${failedWords(failed, "erased (they can still be restored)")}`,
          failed.length ? "warn" : "done",
        );
      } else {
        notify(`Erasing stopped (${j.state}): ${j.message ?? j.errors[0]?.reason ?? "no reason was given"}. Files not yet erased can still be restored.`, "warn");
      }
      setJob(null);
      reload();
      onChanged();
    },
    [notify, onChanged],
  );

  const follow = useCallback(
    (id: number) => {
      call("jobs/get_job", { job_id: id })
        .then((j) => {
          if (j.state === "queued" || j.state === "running" || j.state === "cancelling" || j.state === "paused") {
            setJob(j);
            timer.current = setTimeout(() => follow(id), POLL_MS);
          } else finished(j);
        })
        .catch((e) => {
          setJob(null);
          fail(e, "Following the erase");
        });
    },
    [fail, finished],
  );

  const busy = () => {
    if (!running) return false;
    notify("Files are being erased; wait for it to finish.");
    return true;
  };

  const restore = async () => {
    if (busy()) return;
    if (!tickedRows.length) {
      notify(restorable.length ? "Tick the photos to bring back first." : "Nothing in the vault can be restored.");
      return;
    }
    try {
      const ids = tickedRows.map((r) => r.photo.photo_id);
      const rs = await Promise.all(chunks(ids, MAX_BATCH).map((piece) => call("vault/restore_deleted_photos", { photo_ids: piece })));
      const back = rs.reduce((n, r) => n + r.changed, 0);
      const failed = rs.flatMap((r) => r.failed);
      notify(
        `${photoWords(back)} brought back to their date folders, with their albums, tags and marks.${failedWords(failed, "brought back", ids.length)}`,
        failed.length ? "warn" : "done",
      );
      reload();
      onChanged();
    } catch (e) {
      fail(e, "Restore");
    }
  };

  const askErase = () => {
    if (busy()) return;
    if (!tickedRows.length) {
      notify(restorable.length ? "Tick the photos whose files you want to erase first." : "Every file in the vault is erased already.");
      return;
    }
    setConfirm({ kind: "selected", ids: tickedRows.map((r) => r.photo.photo_id), bytes: tickedRows.reduce((n, r) => n + r.file_size, 0) });
  };

  const askEmpty = async () => {
    if (busy()) return;
    try {
      const p = await call("vault/preview_purge_vault", {});
      if (!p.files) {
        notify("The vault has no files left to erase.");
        return;
      }
      setConfirm({ kind: "all", files: p.files, bytes: p.total_bytes, oldest: p.oldest_deleted });
    } catch (e) {
      fail(e, "Empty the vault");
    }
  };

  const erase = async () => {
    if (!confirm || busy()) return;
    const c = confirm;
    setConfirm(null);
    try {
      const id = c.kind === "all" ? await call("vault/start_purge_vault", {}) : await call("vault/start_purge_deleted_photos", { photo_ids: c.ids });
      setJob({ job_id: id, state: "queued", progress_done: 0, progress_total: null } as JobStatus);
      follow(id);
    } catch (e) {
      fail(e, c.kind === "all" ? "Empty the vault" : "Erase");
    }
  };

  const toggle = (id: number) =>
    setTicked((t) => {
      const n = new Set(t);
      if (n.has(id)) n.delete(id);
      else n.add(id);
      return n;
    });

  const foot = (
    <>
      <div className="dl-foot-words">
        {running ? (
          <div className="dl-progress" role="status">
            <span>
              Erasing {job?.progress_total ? `${job.progress_done.toLocaleString()} of ${fileWords(job.progress_total)}` : "files"}…
            </span>
            <progress max={job?.progress_total ?? 1} value={job?.progress_total ? job.progress_done : undefined} />
          </div>
        ) : (
          <span className="muted">{rows && !rows.length ? "" : ticked.size ? `${ticked.size.toLocaleString()} ticked` : "Tick photos to restore them or erase their files."}</span>
        )}
      </div>
      {rows && !rows.length ? (
        <span className="dl-nothing">Nothing in the vault</span>
      ) : (
        <>
          <button className="btn" onClick={() => setTicked(ticked.size ? new Set() : new Set(restorable.map((r) => r.photo.photo_id)))}>
            {ticked.size ? "Untick all" : "Tick all"}
          </button>
          <button className="btn primary dl-icon-btn" onClick={() => void restore()}>
            <RotateCcw size={14} aria-hidden /> Restore {photoWords(tickedRows.length)}
          </button>
          <button className="btn dl-icon-btn" onClick={askErase}>
            <Trash2 size={14} aria-hidden /> Erase {fileWords(tickedRows.length)} for good…
          </button>
          <button className="btn dl-danger" onClick={() => void askEmpty()}>
            Empty the vault…
          </button>
        </>
      )}
    </>
  );

  return (
    <Modal title="Delete vault" onClose={onClose} className="dl-window" foot={foot} back>
      <p className="dl-sub muted">
        {rows && !rows.length
          ? "Deleted photos wait here until you erase them."
          : rows
            ? `${photoWords(restorable.length)} can be restored · ${sizeWords(restorableBytes)}. Deleted photos wait here until you erase them; erasing removes the file for good but keeps its record and history.`
          : "Loading the delete vault…"}
      </p>
      {confirm && (
        <div className="dl-confirm" role="alertdialog" aria-label="Erase for good">
          <p>
            {confirm.kind === "all" ? (
              <>
                <strong>Empty the vault:</strong> erase {fileWords(confirm.files)} ({sizeWords(confirm.bytes)})
                {confirm.oldest ? `, the oldest deleted on ${dayWords(confirm.oldest)}` : ""}?
              </>
            ) : (
              <>
                <strong>Erase the files of {photoWords(confirm.ids.length)}</strong> ({sizeWords(confirm.bytes)})?
              </>
            )}{" "}
            They cannot be restored afterwards. Their records and history stay, marked as erased.
          </p>
          <div className="dl-confirm-buttons">
            <button className="btn" onClick={() => setConfirm(null)}>
              Keep them
            </button>
            <button className="btn dl-danger" onClick={() => void erase()}>
              Yes, erase {fileWords(confirm.kind === "all" ? confirm.files : confirm.ids.length)} for good
            </button>
          </div>
        </div>
      )}
      {rows && !rows.length && (
        <EmptyState
          icon={<Archive size={30} strokeWidth={1.6} aria-hidden="true" />}
          title="The delete vault is empty"
          actions={
            <button className="btn" onClick={onClose}>
              Back to photos
            </button>
          }
        >
          Photos you delete come here first and can be brought back until you erase them. Erasing removes the file for good but keeps its record and history.
        </EmptyState>
      )}
      {rows && rows.length > 0 && (
        <table className="table dl-table">
          <thead>
            <tr>
              <th />
              <th />
              <th>Photo and why it was deleted</th>
              <th>Deleted</th>
              <th>Size</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => {
              const id = r.photo.photo_id;
              return (
                <tr key={r.deleted_id} className={r.purged ? "purged" : ticked.has(id) ? "on" : ""}>
                  <td>{!r.purged && <input type="checkbox" aria-label={`Tick ${r.photo.file_name}`} checked={ticked.has(id)} onChange={() => toggle(id)} />}</td>
                  <td>
                    <span className="dl-row-thumb">{r.purged ? <span className="muted">No file</span> : <img src={photoImage(r.photo, "small")} alt="" loading="lazy" />}</span>
                  </td>
                  <td>
                    <div>{r.photo.file_name}</div>
                    <div className="muted">{REASON_WORDS[r.reason] ?? r.reason}</div>
                  </td>
                  <td>{dayWords(r.deleted)}</td>
                  <td>{r.purged ? `File erased ${dayWords(r.purged)}` : sizeWords(r.file_size)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </Modal>
  );
}
