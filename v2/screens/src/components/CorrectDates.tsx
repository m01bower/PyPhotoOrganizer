/**
 * Correct date for the chosen photos (one or many), from the right-click menu: the same date picker
 * the details panel uses for one photo, one call for all of them, so one Undo takes it all back.
 * The picker starts at the photos' day when they all share one.
 */
import { useState } from "react";
import { call } from "../api/client";
import { plainDate, UNKNOWN_CHOICES } from "../api/filters";
import type { DateUnknown } from "../api/types";
import { photoStore } from "../state/photoStore";
import { useNotices } from "../state/notices";
import { DatePicker, type DatePrecision } from "./DatePicker";
import { Modal } from "./Dialogs";
import { enteredAnswer } from "./IssuesBox";

/** Where the picker starts: the day (month, year) every chosen photo shares, or empty. */
export function sharedStart(ids: number[]): { value: string; precision: DatePrecision } {
  const takens = ids.map((id) => photoStore.get(id)?.taken ?? null);
  if (!takens.length || takens.some((t) => !t)) return { value: "", precision: "day" };
  const cut = (v: string, p: string) => (p === "year" ? v.slice(0, 4) : p === "month" ? v.slice(0, 7) : v.slice(0, 10));
  const first = takens[0]!;
  const precision: DatePrecision = first.precision === "year" ? "year" : first.precision === "month" ? "month" : "day";
  const value = cut(first.value, precision);
  return takens.every((t) => cut(t!.value, precision) === value) ? { value, precision } : { value: "", precision: "day" };
}

/** Set one date on these photos: one engine call, the notice says how many, and Undo takes it back. */
export function useCorrectDates(onChanged: (ids: number[]) => void) {
  const { notify, fail } = useNotices();
  return async (ids: number[], precision: DatePrecision, value: string): Promise<boolean> => {
    const answer = enteredAnswer(precision, value);
    if (!answer) {
      notify("Choose the day, the month or the year first, or type it, such as 2019-06-16, 2019-06 or 2019.", "info");
      return false;
    }
    try {
      const r = await call("review/set_taken_date", { photo_ids: ids, date: answer });
      onChanged(ids);
      const n = ids.length;
      const same = n - r.changed - r.failed.length;
      const words = [`Date set to ${plainDate(answer.value)} for ${r.changed} photo${r.changed === 1 ? "" : "s"}.`];
      if (same > 0) words.push(`${same} already had this date.`);
      if (r.failed.length) words.push(`${r.failed.length} could not be changed: ${r.failed[0].reason}.`);
      notify(
        words.join(" "),
        r.changed ? "done" : "info",
        r.changed
          ? { label: "Undo", run: () => void call("review/undo_last_decision", {}).then(() => onChanged(ids), (e) => fail(e, "Undo")) }
          : undefined,
      );
      return true;
    } catch (e) {
      fail(e, "Correct date");
      return false;
    }
  };
}

/** Date unknown, decided (CC-082): one engine call for all the photos, the notice says how many, and Undo
 * takes it back. */
export function useDateUnknown(onChanged: (ids: number[]) => void) {
  const { notify, fail } = useNotices();
  return async (ids: number[], about: DateUnknown): Promise<boolean> => {
    try {
      const r = await call("review/set_date_unknown", { photo_ids: ids, about });
      onChanged(ids);
      const words = UNKNOWN_CHOICES.find((c) => c.about === about)?.words ?? "";
      const said = [`Date unknown (${words.toLowerCase()}) for ${r.changed} photo${r.changed === 1 ? "" : "s"}.`];
      if (r.failed.length) said.push(`${r.failed.length} could not be changed: ${r.failed[0].reason}.`);
      notify(
        said.join(" "),
        r.changed ? "done" : "info",
        r.changed
          ? { label: "Undo", run: () => void call("review/undo_last_decision", {}).then(() => onChanged(ids), (e) => fail(e, "Undo")) }
          : undefined,
      );
      return true;
    } catch (e) {
      fail(e, "Date unknown");
      return false;
    }
  };
}

export function CorrectDatesDialog({ ids, onClose, onChanged }: { ids: number[]; onClose: () => void; onChanged: (ids: number[]) => void }) {
  const [start] = useState(() => sharedStart(ids));
  const [value, setValue] = useState(start.value);
  const [precision, setPrecision] = useState<DatePrecision>(start.precision);
  const [unknown, setUnknown] = useState<DateUnknown | null>(null);
  const save = useCorrectDates(onChanged);
  const saveUnknown = useDateUnknown(onChanged);
  const n = ids.length;
  const ready = enteredAnswer(precision, value) !== null;
  const run = async () => {
    if (await (unknown ? saveUnknown(ids, unknown) : save(ids, precision, value))) onClose();
  };
  const forAll = n > 1 ? ` for ${n} photos` : "";
  return (
    <Modal
      title={n === 1 ? "Correct date" : `Correct date for ${n} photos`}
      onClose={onClose}
      className="correct-dates"
      foot={
        <>
          <button className="btn" onClick={onClose}>
            Cancel
          </button>
          <button className="btn primary" onClick={() => void run()}>
            {unknown ? `Date unknown${forAll}` : ready ? `Use ${plainDate(value)}${forAll}` : `Use this date${forAll}`}
          </button>
        </>
      }
    >
      <p className="muted">{n === 1 ? "The date this photo was taken." : `One date for all ${n} photos. Undo takes it back for all of them.`}</p>
      <DatePicker
        autoFocus
        label="Correct date"
        precision={precision}
        value={value}
        near={start.value || undefined}
        onChange={(v, p) => {
          setValue(v);
          setPrecision(p);
        }}
        onSubmit={() => void run()}
        onCancel={onClose}
        unknown={unknown}
        onUnknown={setUnknown}
      />
    </Modal>
  );
}
