/**
 * Schedule a utility (Spec 7, Utilities window › Schedules): every night, some days of the week,
 * or once a month, at a local time; on or off. Opened for a new schedule (spec) or to change one.
 */
import { useState } from "react";
import { call } from "../api/client";
import type { Schedule, UtilityKey } from "../api/types";
import { Modal } from "../components/Dialogs";
import { useNotices } from "../state/notices";
import { DAY_NAMES, isTime, ordinal, scheduleWords } from "./words";

type How = "nightly" | "days" | "monthly";

export function ScheduleDialog({ utility, name, options, existing, onDone, onClose }: {
  utility: UtilityKey;
  name: string;
  options: Record<string, unknown>;
  existing: Schedule | null;
  onDone: () => void;
  onClose: () => void;
}) {
  const { notify, fail } = useNotices();
  const [how, setHow] = useState<How>(
    existing?.day_of_month != null ? "monthly" : existing && existing.days.length < 7 ? "days" : "nightly",
  );
  const [days, setDays] = useState<number[]>(existing && existing.day_of_month == null && existing.days.length < 7 ? existing.days : [6]);
  const [dom, setDom] = useState(existing?.day_of_month ?? 1);
  const [time, setTime] = useState(existing?.time_of_day ?? "02:00");
  const [enabled, setEnabled] = useState(existing?.enabled ?? true);
  const [saving, setSaving] = useState(false);

  const when = {
    days: how === "nightly" ? [0, 1, 2, 3, 4, 5, 6] : how === "days" ? [...days].sort() : [],
    day_of_month: how === "monthly" ? dom : null,
    time_of_day: time,
    enabled,
  };

  const save = async () => {
    if (saving) return;
    if (!isTime(time)) return notify("Type the time as HH:MM, for example 02:00.");
    if (how === "days" && !days.length) return notify("Tick at least one day.");
    setSaving(true);
    try {
      if (existing) await call("utilities/update_schedule", { schedule_id: existing.schedule_id, changes: { ...when, options } });
      else await call("utilities/create_schedule", { spec: { utility, options, ...when } });
      notify(`${name}: ${scheduleWords(when)}.`, "done");
      onDone();
    } catch (e) {
      fail(e, "Saving the schedule");
    } finally {
      setSaving(false);
    }
  };

  const remove = async () => {
    if (!existing) return onClose();
    try {
      await call("utilities/delete_schedule", { schedule_id: existing.schedule_id });
      notify(`${name} is no longer scheduled.`, "done");
      onDone();
    } catch (e) {
      fail(e, "Removing the schedule");
    }
  };

  const toggleDay = (d: number) => setDays((ds) => (ds.includes(d) ? ds.filter((x) => x !== d) : [...ds, d]));

  return (
    <Modal
      title={`Schedule ${name}`}
      onClose={onClose}
      className="ut-schedule-dialog"
      foot={
        <>
          {existing && (
            <button className="btn" onClick={() => void remove()}>
              Remove schedule
            </button>
          )}
          <span className="spacer" />
          <button className="btn" onClick={onClose}>
            Cancel
          </button>
          <button className="btn primary" onClick={() => void save()}>
            Save
          </button>
        </>
      }
    >
      <div className="ut-form">
        <fieldset className="util-group">
          <legend>How often</legend>
          <label className="check-line">
            <input type="radio" name="ut-how" checked={how === "nightly"} onChange={() => setHow("nightly")} /> Every night
          </label>
          <div className="check-line">
            <label className="check-line">
              <input type="radio" name="ut-how" checked={how === "days"} onChange={() => setHow("days")} /> On these days:
            </label>
            {DAY_NAMES.map((d, i) => (
              <label key={d} className="check-line">
                <input type="checkbox" aria-label={d} checked={days.includes(i)} onChange={() => (toggleDay(i), setHow("days"))} /> {d.slice(0, 3)}
              </label>
            ))}
          </div>
          <div className="check-line">
            <label className="check-line">
              <input type="radio" name="ut-how" checked={how === "monthly"} onChange={() => setHow("monthly")} /> Once a month, on the
            </label>
            <select className="input" aria-label="Day of the month" value={dom} onChange={(e) => (setDom(Number(e.target.value)), setHow("monthly"))}>
              {Array.from({ length: 28 }, (_, i) => i + 1).map((d) => (
                <option key={d} value={d}>
                  {ordinal(d)}
                </option>
              ))}
            </select>
          </div>
        </fieldset>
        <label className="check-line">
          At <input className="input" type="time" aria-label="Time" value={time} onChange={(e) => setTime(e.target.value)} />
          <span className="muted">this computer's time</span>
        </label>
        <label className="check-line">
          <input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} /> On
        </label>
        <p className="muted">
          {scheduleWords(when)}. Scheduled utilities run one at a time, even when the app&apos;s window is closed, with the settings chosen now.
        </p>
      </div>
    </Modal>
  );
}
