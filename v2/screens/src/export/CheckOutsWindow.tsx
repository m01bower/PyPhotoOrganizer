/**
 * Checked-out photos (Spec 3, Export, check-out and check-in): every check-out, newest first, by
 * status. Tick check-outs to check them back in, or to approve or turn down what came back. The
 * panel on the right shows the chosen check-out and what came back changed, field by field
 * ("Date: 2013-07-20 → 2014-07-20"), with conflicts flagged.
 */
import { useCallback, useEffect, useState } from "react";
import { call, photoImage } from "../api/client";
import type { BatchResult, CheckInChange, CheckOut, CheckOutStatus } from "../api/types";
import { Modal } from "../components/Dialogs";
import { jobFailures, waitForJob } from "../import/engine";
import { useNotices } from "../state/notices";
import { OUTCOME_WORDS, STATUSES, plural, when } from "./words";
import "./export.css";

const PAGE = 100;

export function CheckOutsWindow({ onClose }: { onClose: () => void }) {
  const { notify, fail } = useNotices();
  const [status, setStatus] = useState<CheckOutStatus | null>(null);
  const [items, setItems] = useState<CheckOut[]>([]);
  const [total, setTotal] = useState(0);
  const [next, setNext] = useState("");
  const [ticked, setTicked] = useState<Set<number>>(new Set());
  const [chosen, setChosen] = useState<CheckOut | null>(null);
  const [changes, setChanges] = useState<CheckInChange[]>([]);
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(
    async (cursor = "") => {
      try {
        const p = await call("checkout/list_check_outs", { status, cursor: cursor || null, page_size: PAGE });
        setItems((old) => (cursor ? [...old, ...p.items] : p.items));
        setTotal(p.total ?? p.items.length);
        setNext(p.next_cursor);
        if (!cursor) setTicked(new Set());
      } catch (e) {
        fail(e, "Listing check-outs");
      }
    },
    [status, fail],
  );

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    if (!chosen || chosen.status === "Out") {
      setChanges([]);
      return;
    }
    let live = true;
    call("checkout/list_check_in_changes", { check_out_id: chosen.check_out_id, page_size: 200 })
      .then((p) => live && setChanges(p.items))
      .catch((e) => live && fail(e, "Reading what came back"));
    return () => {
      live = false;
    };
  }, [chosen, fail]);

  const toggle = (id: number) =>
    setTicked((t) => {
      const n = new Set(t);
      if (n.has(id)) n.delete(id);
      else n.add(id);
      return n;
    });

  /** The ticked check-outs, or the chosen one when none is ticked. */
  const targets = (): CheckOut[] => {
    const t = items.filter((c) => ticked.has(c.check_out_id));
    return t.length ? t : chosen ? [chosen] : [];
  };

  const refresh = async () => {
    await load();
    if (chosen) {
      const fresh = await call("checkout/get_check_out", { check_out_id: chosen.check_out_id }).catch(() => null);
      setChosen(fresh);
    }
  };

  const checkIn = async () => {
    if (busy) return notify(`${busy} Wait for it to finish.`);
    const out = targets().filter((c) => c.status === "Out");
    if (!out.length) {
      return notify(targets().length ? "Only photos that are still Out can be checked in." : "Tick the check-outs to check in first.", "warn");
    }
    setBusy(`Checking in ${plural(out.length, "photo")}.`);
    try {
      const end = await waitForJob(await call("checkout/start_check_in", { check_out_ids: out.map((c) => c.check_out_id) }));
      const problems = jobFailures(end);
      notify(
        `Checked in ${plural(Number(end.result?.changed ?? 0), "photo")}.` + (problems.length ? ` Not checked in: ${problems.slice(0, 3).join("; ")}.` : ""),
        problems.length ? "warn" : "done",
      );
      await refresh();
    } catch (e) {
      fail(e, "Checking in");
    } finally {
      setBusy(null);
    }
  };

  const decide = async (approve: boolean) => {
    if (busy) return notify(`${busy} Wait for it to finish.`);
    const waiting = targets().filter((c) => c.status === "In review");
    if (!waiting.length) {
      return notify(targets().length ? "Only check-outs waiting In review can be approved or turned down." : "Tick the check-outs waiting In review first.", "warn");
    }
    try {
      const fn = approve ? "checkout/approve_check_in" : "checkout/reject_check_in";
      const r: BatchResult = await call(fn, { check_out_ids: waiting.map((c) => c.check_out_id) });
      const why = r.failed.map((f) => f.reason).slice(0, 3).join("; ");
      notify(
        `${approve ? "Accepted the changes of" : "Turned down the changes of"} ${plural(r.changed, "photo")}.` + (why ? ` Not done: ${why}.` : ""),
        r.failed.length ? "warn" : "done",
      );
      await refresh();
    } catch (e) {
      fail(e, approve ? "Approving" : "Turning down");
    }
  };

  return (
    <Modal
      title="Checked-out photos"
      className="checkouts-window"
      onClose={onClose}
      back
      foot={
        <>
          <span className="muted small">{busy ?? `${plural(total, "check-out")}${ticked.size ? `, ${ticked.size} ticked` : ""}`}</span>
          <span className="spacer" />
          <button className="btn" onClick={() => void checkIn()}>
            Check in
          </button>
          <button className="btn" onClick={() => void decide(false)}>
            Turn down changes
          </button>
          <button className="btn primary" onClick={() => void decide(true)}>
            Approve changes
          </button>
        </>
      }
    >
      <div className="ex-columns">
        <div className="col co-list">
          <div className="seg" role="radiogroup" aria-label="Status">
            {[null, ...STATUSES].map((s) => (
              <button key={s ?? "all"} role="radio" aria-checked={status === s} className={status === s ? "on" : ""} onClick={() => setStatus(s)}>
                {s ?? "All"}
              </button>
            ))}
          </div>
          {!items.length ? (
            <p className="muted">
              {status ? `No check-outs are ${status}.` : "Nothing has been checked out. Select photos, then File > Export… with Check out ticked."}
            </p>
          ) : (
            <table className="co-table">
              <thead>
                <tr>
                  <th aria-label="Tick" />
                  <th>Photo</th>
                  <th>Status</th>
                  <th>Folder</th>
                  <th>Checked out</th>
                </tr>
              </thead>
              <tbody>
                {items.map((c) => (
                  <tr
                    key={c.check_out_id}
                    className={chosen?.check_out_id === c.check_out_id ? "on" : ""}
                    onClick={() => setChosen(c)}
                  >
                    <td onClick={(e) => e.stopPropagation()}>
                      <input type="checkbox" aria-label={`Tick ${c.photo.file_name}`} checked={ticked.has(c.check_out_id)} onChange={() => toggle(c.check_out_id)} />
                    </td>
                    <td>
                      <img className="co-thumb" alt="" src={photoImage(c.photo, "small")} />
                      {c.photo.file_name}
                    </td>
                    <td>
                      {c.status}
                      {c.has_conflict && <span className="co-flag" title="Something disagrees with the archive"> ⚑</span>}
                    </td>
                    <td>{c.destination_name}</td>
                    <td>{when(c.checked_out)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {next && (
            <button className="link" onClick={() => void load(next)}>
              Show more
            </button>
          )}
        </div>

        <aside className="ex-preview" aria-label="The chosen check-out">
          {!chosen ? (
            <p className="muted">Choose a check-out to see what came back.</p>
          ) : (
            <>
              <img className="co-large" alt="" src={photoImage(chosen.photo, "medium")} />
              <p>
                <strong>{chosen.photo.file_name}</strong>
                <br />
                <span className="muted small">
                  {chosen.mode === "enriched" ? "Enriched" : "Original"} to {chosen.destination_name}, {when(chosen.checked_out)}
                </span>
              </p>
              <p>
                {chosen.status}
                {chosen.checked_in ? `, back ${when(chosen.checked_in)}` : ""}
              </p>
              {chosen.outcome && <p className="muted">{OUTCOME_WORDS[chosen.outcome]}</p>}
              {chosen.status === "Out" ? (
                <p className="muted small">Still out. Check it in when you have finished editing it.</p>
              ) : !changes.length ? (
                <p className="muted small">No dates, keywords, rating or place came back changed.</p>
              ) : (
                <ul className="co-changes" aria-label="What came back changed">
                  {changes.map((ch, i) => (
                    <li key={i} className={ch.conflict ? "conflict" : ""}>
                      <strong>{ch.field}:</strong> {ch.old ?? "none"} → {ch.new ?? "none"}
                      {ch.conflict && <span className="small"> (disagrees with the archive)</span>}
                    </li>
                  ))}
                </ul>
              )}
            </>
          )}
        </aside>
      </div>
    </Modal>
  );
}
