/**
 * Trash, section 2: "In the delete vault" (Spec 7, Delete marked photos; board DeleteVault; D-46):
 * every photo in the vault with why and when it was deleted. Restore brings ticked photos back to
 * their date folders with their albums, tags and marks (vault.restore_deleted_photos); a photo rejected while
 * it waited for approval goes back to waiting (CC-088), and the message says so.
 *
 * Two ways to erase, each asking twice on screen, never in a browser dialog, then running the
 * engine's job with progress:
 * - "Erase N files for good…" and "Empty the vault…" (vault.start_purge_deleted_photos,
 *   vault.start_purge_vault): the file goes, the record stays, so the app knows the photo if it turns
 *   up again. Erased records stay in this list, in the group "Erased files (N): records kept, files
 *   gone", closed until opened, so nothing seems to vanish.
 * - "Erase and forget completely…" (vault.start_forget_deleted_photos, CC-041): the file and every
 *   record go; erased records can be forgotten too. Those rows leave the list, and the message says so.
 *
 * Everything shown comes from the engine and is loaded again whenever `token` changes, and the ticks
 * are cleared then, so the list always shows what a reopen would show (the Erased files group opens
 * by itself after an erase, so the erased rows are seen to stay).
 *
 * Its actions go into Trash's pinned bar (`bar`) while it is the section in view, and the erase
 * confirmations right above the bar (`ask`), so neither is ever scrolled out of view however long
 * the list. When `collapsed`, a long list shows its first rows and "Show all N".
 */
import { Archive, ChevronDown, ChevronRight, RotateCcw, Trash2 } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { call } from "../api/client";
import { Thumb } from "../components/Thumb";
import type { DeletedPhoto, JobStatus, Page } from "../api/types";
import { useNotices } from "../state/notices";
import { MAX_BATCH, REASON_WORDS, backFromVaultWords, chunks, dayWords, failedWords, fileWords, photoWords, sizeWords } from "./words";

const POLL_MS = 400;

/** Rows shown while the section is collapsed. */
export const VAULT_FEW = 6;

type Kind = "selected" | "all" | "forget";
type Confirm = null | { kind: "selected"; ids: number[]; bytes: number } | { kind: "all"; files: number; bytes: number; oldest: string | null } | { kind: "forget"; ids: number[]; erased: number };

export function VaultSection({ token, keepTicks = false, onChanged, onLoaded, collapsed = false, bar = null, ask = null, onCount }: {
  /** Changes after every action in either section: everything is loaded again from the engine. */
  token: number;
  /** This load follows a change made elsewhere: the ticks stay as they are. */
  keepTicks?: boolean;
  /** Photos were restored, erased or forgotten: both sections and the grid reload. */
  onChanged: () => void;
  /** The list has loaded (again). */
  onLoaded?: () => void;
  /** Show only the first rows of a long list, with "Show all N" (Trash opened by the Delete key). */
  collapsed?: boolean;
  /** Trash's pinned action bar while this section is the one in view; null otherwise. */
  bar?: HTMLElement | null;
  /** Right above the pinned bar: where the erase confirmations show. */
  ask?: HTMLElement | null;
  /** How many photos are in the vault (null while loading), for the bar's switch. */
  onCount?: (n: number | null) => void;
}) {
  const { notify, fail } = useNotices();
  const [rows, setRows] = useState<DeletedPhoto[] | null>(null);
  const [ticked, setTicked] = useState<Set<number>>(new Set());
  const [confirm, setConfirm] = useState<Confirm>(null);
  const [job, setJob] = useState<JobStatus | null>(null);
  const [erasedOpen, setErasedOpen] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout>>();
  const jobKind = useRef<Kind>("selected");
  const [all, setAll] = useState(!collapsed);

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
      if (live) {
        setRows(all);
        // after any action here the list is as a reopen shows it, nothing ticked; a change elsewhere leaves the ticks
        setTicked((t) => (keepTicks ? new Set(all.filter((r) => t.has(r.photo.photo_id)).map((r) => r.photo.photo_id)) : new Set()));
        onLoaded?.();
      }
    })().catch((e) => {
      if (!live) return;
      fail(e, "The delete vault");
      setRows([]);
      onLoaded?.();
    });
    return () => {
      live = false;
    };
  }, [fail, token]); // eslint-disable-line react-hooks/exhaustive-deps -- onLoaded is read when the list arrives

  useEffect(() => () => clearTimeout(timer.current), []);

  useEffect(() => onCount?.(rows ? rows.length : null), [rows, onCount]);

  const restorable = rows?.filter((r) => !r.purged) ?? [];
  const erased = rows?.filter((r) => r.purged) ?? [];
  const restorableBytes = restorable.reduce((n, r) => n + r.file_size, 0);
  const tickedRows = rows?.filter((r) => ticked.has(r.photo.photo_id)) ?? [];
  const tickedWaiting = tickedRows.filter((r) => !r.purged);
  const running = !!job && (job.state === "queued" || job.state === "running" || job.state === "cancelling");

  const finished = useCallback(
    (j: JobStatus) => {
      const result = (j.result ?? {}) as { changed?: number; failed?: { id: number; code: string; reason: string }[]; bytes_freed?: number };
      const forgetting = jobKind.current === "forget";
      if (j.state === "succeeded") {
        const failed = result.failed ?? [];
        const changed = result.changed ?? 0;
        notify(
          forgetting
            ? `${photoWords(changed)} forgotten completely, ${sizeWords(result.bytes_freed ?? 0)} freed: their files and every record are gone, so they have left this list. If one is imported again it comes back as a new photo.${failedWords(failed, "forgotten (they are still in the vault)")}`
            : `${fileWords(changed)} erased for good, ${sizeWords(result.bytes_freed ?? 0)} freed. Their records stay in the vault under “Erased files”.${failedWords(failed, "erased (they can still be restored)")}`,
          failed.length ? "warn" : "done",
          undefined,
          changed ? { final: forgetting ? "their files and records are gone for good." : "the files are gone for good." } : undefined,
        );
        if (!forgetting && changed) setErasedOpen(true);
      } else {
        notify(`${forgetting ? "Forgetting" : "Erasing"} stopped (${j.state}): ${j.message ?? j.errors[0]?.reason ?? "no reason was given"}. Photos not yet done are still in the vault.`, "warn");
      }
      setJob(null);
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
          onChanged();
        });
    },
    [fail, finished, onChanged],
  );

  const busy = () => {
    if (!running) return false;
    notify("Files are being erased; wait for it to finish.");
    return true;
  };

  const restore = async () => {
    if (busy()) return;
    if (!tickedWaiting.length) {
      notify(
        tickedRows.length ? "The ticked photos' files were erased, so they cannot come back." : restorable.length ? "Tick the photos to bring back first." : "Nothing in the vault can be restored.",
      );
      return;
    }
    try {
      const ids = tickedWaiting.map((r) => r.photo.photo_id);
      const rs = await Promise.all(chunks(ids, MAX_BATCH).map((piece) => call("vault/restore_deleted_photos", { photo_ids: piece })));
      const back = rs.reduce((n, r) => n + r.changed, 0);
      const waiting = rs.reduce((n, r) => n + (r.waiting ?? 0), 0);
      const failed = rs.flatMap((r) => r.failed);
      notify(
        `${backFromVaultWords(back, waiting)}${failedWords(failed, "brought back", ids.length)}`,
        failed.length ? "warn" : "done",
        undefined,
        back ? { final: "to move them to Trash again, press X on them and then Delete." } : undefined,
      );
    } catch (e) {
      fail(e, "Restore");
    }
    onChanged();
  };

  const askErase = () => {
    if (busy()) return;
    if (!tickedWaiting.length) {
      notify(
        tickedRows.length
          ? "The ticked photos' files are erased already. To remove their records too, use Erase and forget completely."
          : restorable.length
            ? "Tick the photos whose files you want to erase first."
            : "Every file in the vault is erased already.",
      );
      return;
    }
    setConfirm({ kind: "selected", ids: tickedWaiting.map((r) => r.photo.photo_id), bytes: tickedWaiting.reduce((n, r) => n + r.file_size, 0) });
  };

  const askForget = () => {
    if (busy()) return;
    if (!tickedRows.length) {
      notify(rows?.length ? "Tick the photos to forget first. Erased ones can be ticked too: open “Erased files”." : "The delete vault is empty.");
      return;
    }
    setConfirm({ kind: "forget", ids: tickedRows.map((r) => r.photo.photo_id), erased: tickedRows.filter((r) => r.purged).length });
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
    jobKind.current = c.kind;
    try {
      const id =
        c.kind === "all"
          ? await call("vault/start_purge_vault", {})
          : c.kind === "forget"
            ? await call("vault/start_forget_deleted_photos", { photo_ids: c.ids })
            : await call("vault/start_purge_deleted_photos", { photo_ids: c.ids });
      setJob({ job_id: id, state: "queued", progress_done: 0, progress_total: null } as JobStatus);
      follow(id);
    } catch (e) {
      fail(e, c.kind === "all" ? "Empty the vault" : c.kind === "forget" ? "Erase and forget completely" : "Erase");
    }
  };

  const toggle = (id: number) =>
    setTicked((t) => {
      const n = new Set(t);
      if (n.has(id)) n.delete(id);
      else n.add(id);
      return n;
    });

  const row = (r: DeletedPhoto) => {
    const id = r.photo.photo_id;
    return (
      <tr key={r.deleted_id} className={`${r.purged ? "purged" : ""}${ticked.has(id) ? " on" : ""}`}>
        <td>
          <input type="checkbox" aria-label={`Tick ${r.photo.file_name}`} checked={ticked.has(id)} onChange={() => toggle(id)} />
        </td>
        <td>
          <span className="dl-row-thumb">{r.purged ? <span className="muted">No file</span> : <Thumb photo={r.photo} size="small" loading="lazy" />}</span>
        </td>
        <td>
          <div>{r.photo.file_name}</div>
          <div className="muted">{REASON_WORDS[r.reason] ?? r.reason}</div>
        </td>
        <td>{dayWords(r.deleted)}</td>
        <td>{r.purged ? `File erased ${dayWords(r.purged)}` : sizeWords(r.file_size)}</td>
      </tr>
    );
  };

  const confirmWords = confirm && (
    <div className="dl-confirm" role="alertdialog" aria-label={confirm.kind === "forget" ? "Erase and forget completely" : "Erase for good"}>
      {confirm.kind === "forget" ? (
        <>
          <p>
            <strong>Erase and forget {photoWords(confirm.ids.length)} completely?</strong>
            {confirm.erased ? ` (${confirm.erased.toLocaleString()} of them erased already.)` : ""}
          </p>
          <p>
            Erase for good: the file is gone, a record stays so the app can recognise the photo if it turns up again. Erase and forget completely: the file and
            every record are gone; if the photo is imported again it comes back as new.
          </p>
          <p>Their albums, tags, marks and history go with them. This cannot be undone.</p>
        </>
      ) : (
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
          They cannot be restored afterwards. Their records and history stay in the vault, under “Erased files”.
        </p>
      )}
      <div className="dl-confirm-buttons">
        <button className="btn" onClick={() => setConfirm(null)}>
          Keep them
        </button>
        <button className="btn dl-danger" onClick={() => void erase()}>
          {confirm.kind === "forget"
            ? `Yes, erase and forget ${photoWords(confirm.ids.length)}`
            : `Yes, erase ${fileWords(confirm.kind === "all" ? confirm.files : confirm.ids.length)} for good`}
        </button>
      </div>
    </div>
  );

  return (
    <section className="dl-section" aria-labelledby="dl-vault-title">
      <h2 className="dl-section-title" id="dl-vault-title">
        <Archive size={15} aria-hidden /> In the delete vault
        <span className="muted dl-section-sub">
          {rows ? `${photoWords(restorable.length)} can be restored · ${sizeWords(restorableBytes)}${erased.length ? ` · ${fileWords(erased.length)} erased` : ""}` : "Loading the delete vault…"}
        </span>
      </h2>
      {confirmWords && (ask ? createPortal(confirmWords, ask) : confirmWords)}
      {rows && !rows.length ? (
        <p className="dl-none" role="status" aria-label="The delete vault is empty">
          <strong>The delete vault is empty.</strong> <span className="muted">Photos you delete come here and can be brought back until you erase them.</span>
        </p>
      ) : rows ? (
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
            {!restorable.length && (
              <tr>
                <td colSpan={5} className="muted">
                  No photos are waiting in the vault: nothing can be restored.
                </td>
              </tr>
            )}
            {(all ? restorable : restorable.slice(0, VAULT_FEW)).map(row)}
            {!all && restorable.length > VAULT_FEW && (
              <tr className="dl-show-row">
                <td colSpan={5}>
                  <button className="btn dl-show-all" onClick={() => setAll(true)}>
                    Show all {photoWords(restorable.length)}
                  </button>
                </td>
              </tr>
            )}
            {erased.length > 0 && (
              <tr className="dl-erased-head">
                <td colSpan={5}>
                  <button className="dl-erased-toggle" aria-expanded={erasedOpen} onClick={() => setErasedOpen(!erasedOpen)}>
                    {erasedOpen ? <ChevronDown size={14} aria-hidden /> : <ChevronRight size={14} aria-hidden />} Erased files ({erased.length.toLocaleString()}): records kept,
                    files gone
                  </button>
                </td>
              </tr>
            )}
            {erasedOpen && erased.map(row)}
          </tbody>
        </table>
      ) : null}
      {bar &&
        createPortal(
          !rows ? (
            <div className="dl-foot-words muted">Loading the delete vault…</div>
          ) : !rows.length ? (
            <div className="dl-foot-words">
              <span className="muted">The delete vault is empty: nothing to restore or erase.</span>
            </div>
          ) : (
        <>
          <div className="dl-foot-words dl-words-row">
            {running ? (
              <div className="dl-progress" role="status">
                <span>
                  {jobKind.current === "forget" ? "Forgetting" : "Erasing"} {job?.progress_total ? `${job.progress_done.toLocaleString()} of ${fileWords(job.progress_total)}` : "files"}…
                </span>
                <progress max={job?.progress_total ?? 1} value={job?.progress_total ? job.progress_done : undefined} />
              </div>
            ) : (
              <span className="muted">{ticked.size ? `${ticked.size.toLocaleString()} ticked` : "Tick photos to restore them or erase them."}</span>
            )}
          </div>
          <button className="btn" onClick={() => setTicked(ticked.size ? new Set() : new Set(restorable.map((r) => r.photo.photo_id)))}>
            {ticked.size ? "Untick all" : "Tick all"}
          </button>
          <button className="btn primary dl-icon-btn" onClick={() => void restore()}>
            <RotateCcw size={14} aria-hidden /> Restore {photoWords(tickedWaiting.length)}
          </button>
          <button className="btn dl-icon-btn" onClick={askErase}>
            <Trash2 size={14} aria-hidden /> Erase {fileWords(tickedWaiting.length)} for good…
          </button>
          <button className="btn dl-icon-btn" onClick={askForget}>
            Erase and forget completely…
          </button>
          <button className="btn dl-danger" onClick={() => void askEmpty()}>
            Empty the vault…
          </button>
        </>
          ),
          bar,
        )}
    </section>
  );
}
