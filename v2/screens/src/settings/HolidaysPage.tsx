/**
 * Settings › Holidays: the holiday calendar (Spec 3, Holiday calendar; CC-017). No board draws it, so it
 * follows the other Settings pages' look. The operator's holidays with a switch each, this year's dates and
 * their windows; search the catalogue (every country and religion of the holidays library); add all
 * holidays of one country or religion; add their own dates (birthdays, anniversaries). The Filter window's
 * Holidays rule and the holiday grouping use the holidays switched on here.
 */
import { Search } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ApiCallError, call } from "../api/client";
import type { Holiday, HolidayCalendar, HolidayDate, LibraryHoliday, SameDayHoliday } from "../api/types";
import { useNotices } from "../state/notices";
import { HOLIDAYS_CHANGED } from "./holidaysFeature";
import { Page, Row, Section } from "./parts";


const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const RESULTS = 25;

function changed() {
  window.dispatchEvent(new Event(HOLIDAYS_CHANGED));
}

/** "Thursday 26 November" from "2026-11-26T00:00:00". */
function dayWords(iso: string): string {
  return new Date(`${iso.slice(0, 10)}T12:00:00`).toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long" });
}

/** A holiday's window in a year: "Thursday 26 November to Sunday 29 November", "from 18:00 on Wednesday 31 December". */
export function windowWords(d: HolidayDate): string {
  const time = d.start.slice(11, 16);
  const from = time !== "00:00" ? `from ${time} on ${dayWords(d.start)}` : dayWords(d.start);
  return d.start.slice(0, 10) === d.end.slice(0, 10) ? from : `${from} to ${dayWords(d.end)}`;
}

/** Where a holiday comes from, in words: a country's name, a religion, Everywhere, or the operator's own. */
function originWords(h: Holiday | LibraryHoliday, names: Map<string, string>): string {
  if ("source" in h && h.source !== "library") {
    return h.source === "personal" ? (h.since_year ? `Your own date, since ${h.since_year}` : "Your own date") : "Your own yearly date";
  }
  const key = h.library_key ?? "";
  const calendar = key.includes(":") ? key.slice(0, key.indexOf(":")) : "";
  if (h.country) return names.get(h.country) ?? h.country;
  if (h.religion) return h.religion;
  return names.get(calendar) ?? "Everywhere";
}

const CATEGORY_WORDS: Record<string, string> = { public: "public holiday", religious: "religious", optional: "observed, not a day off" };

export function HolidaysPage({ onFeatures }: { onFeatures?: () => void }) {
  const { notify, fail } = useNotices();
  const year = new Date().getFullYear();
  const [holidays, setHolidays] = useState<Holiday[] | null>(null);
  const [dates, setDates] = useState<Map<number, HolidayDate>>(new Map());
  const [calendars, setCalendars] = useState<HolidayCalendar[]>([]);
  const [off, setOff] = useState(false);
  const [editing, setEditing] = useState<number | null>(null);
  const [removing, setRemoving] = useState<number | null>(null);
  /** The last date seen for each holiday, so a holiday switched off keeps its place in the list. */
  const known = useRef<Map<number, HolidayDate>>(new Map());

  const load = useCallback(async () => {
    try {
      const [h, d] = await Promise.all([
        call("filters/list_holidays", { page_size: 1000 }),
        call("filters/list_holiday_dates", { year, page_size: 1000 }),
      ]);
      const byId = new Map(d.items.map((x) => [x.holiday_id, x]));
      byId.forEach((v, k) => known.current.set(k, v));
      setHolidays(h.items);
      setDates(byId);
      setOff(false);
    } catch (e) {
      if (e instanceof ApiCallError && e.code === "NOT_AVAILABLE") setOff(true);
      else fail(e, "Reading the holiday calendar");
    }
  }, [fail, year]);

  const loadCalendars = useCallback(() => {
    call("filters/list_holiday_calendars", { page_size: 1000 })
      .then((p) => setCalendars(p.items))
      .catch(() => undefined); // the picker then says there is nothing to choose
  }, []);

  useEffect(() => {
    void load();
    loadCalendars();
  }, [load, loadCalendars]);

  const names = useMemo(() => new Map(calendars.map((c) => [c.calendar, c.name])), [calendars]);
  const after = () => {
    void load();
    loadCalendars();
    changed();
  };

  const sorted = useMemo(() => {
    const at = (h: Holiday) => known.current.get(h.holiday_id)?.start.slice(5) ?? "99";
    return [...(holidays ?? [])].sort((a, b) => at(a).localeCompare(at(b)) || a.name.localeCompare(b.name));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [holidays, dates]);

  const flip = async (h: Holiday) => {
    try {
      await call("filters/update_holiday", { holiday_id: h.holiday_id, changes: { enabled: !h.enabled } });
      notify(`${h.name} is ${h.enabled ? "off: it is left out of the Holidays rule and holiday groups, and kept here" : "on"}.`, "done");
      after();
    } catch (e) {
      fail(e, `Turning ${h.name} ${h.enabled ? "off" : "on"}`);
    }
  };

  const remove = async (h: Holiday) => {
    try {
      await call("filters/delete_holiday", { holiday_id: h.holiday_id });
      setRemoving(null);
      notify(`${h.name} was taken out of your calendar.`, "done");
      after();
    } catch (e) {
      setRemoving(null);
      // CONFLICT names the smart albums (D-44) and the review lists whose rules use the holiday.
      const conflict = e instanceof ApiCallError && e.code === "CONFLICT";
      const albumWords = conflict ? ((e.details.albums as string[] | undefined) ?? []).map((n) => `“${n}”`) : [];
      const ids = conflict ? ((e.details.filters as number[] | undefined) ?? []) : [];
      if (!conflict || (!albumWords.length && !ids.length)) return fail(e, `Removing ${h.name}`);
      let words = ids.map((id) => `list ${id}`);
      if (ids.length) {
        try {
          const saved = await call("filters/list_saved_filters", { page_size: 1000 });
          words = ids.map((id) => `“${saved.items.find((f) => f.filter_id === id)?.name ?? `list ${id}`}”`);
        } catch {
          // the numbers will do
        }
      }
      const parts = [
        albumWords.length ? `the smart ${albumWords.length === 1 ? "album" : "albums"} ${albumWords.join(", ")}` : "",
        words.length ? `the review ${words.length === 1 ? "list" : "lists"} ${words.join(", ")}` : "",
      ].filter(Boolean);
      const n = albumWords.length + words.length;
      notify(
        `${h.name} is used by ${parts.join(" and ")}. Change ${n === 1 ? "its rules" : "their rules"} first, or switch the holiday off instead.`,
        "warn",
      );
    }
  };

  if (off) {
    return (
      <Page title="Holidays">
        <Row label="Holidays is off" note="Turn on Holidays under Features to choose holidays and find their photos.">
          <button className="btn primary" onClick={() => (onFeatures ? onFeatures() : notify("Open Settings › Features and turn on Holidays."))}>
            Open Features
          </button>
        </Row>
      </Page>
    );
  }

  return (
    <Page
      title="Holidays"
      note="The holidays switched on here name and find your photos: the Holidays rule in the Filter window and grouping by holiday use them. Holidays that move (Thanksgiving, Easter, Hanukkah, Eid, Diwali) get the right day in every year of your archive."
    >
      <Section title="Your calendar" note={`Switch a holiday off to leave it out without losing its settings. Dates are for ${year}.`}>
        {holidays === null ? (
          <p className="muted">Loading…</p>
        ) : !holidays.length ? (
          <div className="st-empty">
            <strong>Your calendar is empty</strong>
            <span className="muted">Find holidays below, add all of a country's or religion's at once, or add your own dates.</span>
          </div>
        ) : (
          <div className="st-list" aria-label="Your holidays">
            {sorted.map((h) => {
              const d = dates.get(h.holiday_id);
              const when = !h.enabled ? "Switched off" : d ? windowWords(d) : `No date in ${year}`;
              return (
                <div key={h.holiday_id} className="hd-item">
                  <div className="hd-line">
                    <div className="st-row-words">
                      <span className="hd-name">{h.name}</span>
                      <span className="st-note">
                        {originWords(h, names)} · {when}
                      </span>
                    </div>
                    <div className="st-row-control">
                      <button className="btn ghost" onClick={() => setEditing(editing === h.holiday_id ? null : h.holiday_id)} aria-expanded={editing === h.holiday_id}>
                        Change…
                      </button>
                      <button className="btn ghost" onClick={() => setRemoving(h.holiday_id)}>
                        Remove
                      </button>
                      <button type="button" role="switch" aria-checked={h.enabled} aria-label={`${h.name} on`} className={`switch${h.enabled ? " on" : ""}`} onClick={() => void flip(h)}>
                        <span className="switch-knob" />
                      </button>
                    </div>
                  </div>
                  {removing === h.holiday_id && (
                    <div className="hd-confirm" role="group" aria-label={`Remove ${h.name}`}>
                      <span>
                        Take {h.name} out of your calendar?{" "}
                        {h.source === "library" ? "You can add it again from the catalogue." : "Its day and window are forgotten."}
                      </span>
                      <button className="btn danger" onClick={() => void remove(h)}>
                        Remove
                      </button>
                      <button className="btn" onClick={() => setRemoving(null)}>
                        Keep
                      </button>
                    </div>
                  )}
                  {editing === h.holiday_id && (
                    <HolidayEditorForm
                      holiday={h}
                      onDone={(saved) => {
                        setEditing(null);
                        if (saved) after();
                      }}
                    />
                  )}
                </div>
              );
            })}
          </div>
        )}
      </Section>
      <FindHolidays names={names} onAdded={after} />
      <AddCalendar calendars={calendars} onAdded={after} />
      <AddOwnDate onAdded={after} />
    </Page>
  );
}

/** Change one holiday: its window (days before and after, start time) and its name in groups; for the operator's
 * own dates also the name and day. Checked here in plain words before it is sent. */
function HolidayEditorForm({ holiday: h, onDone }: { holiday: Holiday; onDone: (saved: boolean) => void }) {
  const { notify, fail } = useNotices();
  const own = h.source !== "library";
  const [before, setBefore] = useState(String(h.days_before));
  const [afterDays, setAfterDays] = useState(String(h.days_after));
  const [start, setStart] = useState(h.start_time ?? "");
  const [template, setTemplate] = useState(h.name_template);
  const [name, setName] = useState(h.name);
  const [month, setMonth] = useState(h.month ?? 1);
  const [day, setDay] = useState(String(h.day ?? 1));
  const [since, setSince] = useState(h.since_year ? String(h.since_year) : "");

  const save = async () => {
    const b = Number(before);
    const a = Number(afterDays);
    if (!Number.isInteger(b) || !Number.isInteger(a) || b < 0 || a < 0 || b > 60 || a > 60) return notify("Days before and after are whole numbers from 0 to 60.");
    if (!template.includes("{name}") && !template.includes("{year}")) return notify("The name in groups needs {name} or {year}, such as {name} {year}.");
    const changes: Record<string, unknown> = { days_before: b, days_after: a, start_time: start || null, name_template: template };
    if (own) {
      const d = Number(day);
      if (!name.trim()) return notify("Give the date a name, such as Anna's birthday.");
      if (!Number.isInteger(d) || d < 1 || d > new Date(2000, month, 0).getDate()) return notify(`${MONTHS[month - 1]} has no day ${day || "0"}.`);
      if (since && !/^\d{4}$/.test(since)) return notify("The first year is a year such as 1985, or empty for every year.");
      Object.assign(changes, { name: name.trim(), month, day: d, since_year: since ? Number(since) : null });
    }
    try {
      await call("filters/update_holiday", { holiday_id: h.holiday_id, changes });
      notify(`${own ? name.trim() : h.name} was changed.`, "done");
      onDone(true);
    } catch (e) {
      fail(e, `Changing ${h.name}`);
    }
  };

  return (
    <div className="hd-edit" role="group" aria-label={`Change ${h.name}`}>
      {own && (
        <>
          <Row label="Name">
            <input className="input st-wide" aria-label="Name" value={name} onChange={(e) => setName(e.target.value)} />
          </Row>
          <Row label="Day">
            <DayPicker month={month} day={day} onMonth={setMonth} onDay={setDay} />
          </Row>
          <Row label="First year" note="Empty for every year; a birth year leaves out the years before it.">
            <input className="input st-small" aria-label="First year" inputMode="numeric" value={since} onChange={(e) => setSince(e.target.value)} placeholder="Every year" />
          </Row>
        </>
      )}
      <Row label="Days before" note="Photos from these days before the holiday count too (Christmas Eve for Christmas).">
        <input className="input st-small" type="number" min={0} max={60} aria-label="Days before" value={before} onChange={(e) => setBefore(e.target.value)} />
      </Row>
      <Row label="Days after" note="And these days after it (the weekend after Thanksgiving).">
        <input className="input st-small" type="number" min={0} max={60} aria-label="Days after" value={afterDays} onChange={(e) => setAfterDays(e.target.value)} />
      </Row>
      <Row label="Starts at" note="Empty: from the start of the first day. New Year starts at 18:00 on 31 December.">
        <input className="input st-small" type="time" aria-label="Starts at" value={start} onChange={(e) => setStart(e.target.value)} />
      </Row>
      <Row label="Name in groups" note="{name} and {year} are filled in: “{name} {year}” reads Christmas 2019.">
        <input className="input" aria-label="Name in groups" value={template} onChange={(e) => setTemplate(e.target.value)} />
      </Row>
      <div className="hd-buttons">
        <button className="btn primary" onClick={() => void save()}>
          Save
        </button>
        <button className="btn" onClick={() => onDone(false)}>
          Cancel
        </button>
      </div>
    </div>
  );
}

function DayPicker({ month, day, onMonth, onDay }: { month: number; day: string; onMonth: (m: number) => void; onDay: (d: string) => void }) {
  return (
    <span className="st-pair">
      <input className="input hd-day" type="number" min={1} max={31} aria-label="Day of the month" value={day} onChange={(e) => onDay(e.target.value)} />
      <select className="input" aria-label="Month" value={month} onChange={(e) => onMonth(Number(e.target.value))}>
        {MONTHS.map((m, i) => (
          <option key={m} value={i + 1}>
            {m}
          </option>
        ))}
      </select>
    </span>
  );
}

/** Search the catalogue as the operator types; each result has Add, or says it is in the calendar already. */
function FindHolidays({ names, onAdded }: { names: Map<string, string>; onAdded: () => void }) {
  const { notify, fail } = useNotices();
  const [text, setText] = useState("");
  const [found, setFound] = useState<{ items: LibraryHoliday[]; total: number; text: string } | null>(null);
  const [shown, setShown] = useState(RESULTS);

  const find = useCallback(
    async (t: string, quiet = false) => {
      if (!t.trim()) {
        setFound(null);
        if (!quiet) notify("Type a holiday, a country or a religion first, such as Thanksgiving, Sweden or Hindu.");
        return;
      }
      try {
        const page = await call("filters/find_library_holidays", { text: t.trim(), page_size: 1000 });
        setFound({ items: page.items, total: page.total ?? page.items.length, text: t.trim() });
        setShown(RESULTS);
      } catch (e) {
        fail(e, "Finding holidays");
      }
    },
    [fail, notify],
  );

  useEffect(() => {
    if (text.trim().length < 2) return;
    const t = setTimeout(() => void find(text, true), 250);
    return () => clearTimeout(t);
  }, [text, find]);

  const add = async (h: LibraryHoliday) => {
    try {
      await call("filters/add_holiday_from_library", { library_key: h.library_key });
      notify(`${h.name} (${originWords(h, names)}) was added to your calendar.`, "done");
      setFound((f) => f && { ...f, items: f.items.map((x) => (x.library_key === h.library_key ? { ...x, in_calendar: true } : x)) });
      onAdded();
    } catch (e) {
      const copyOf = e instanceof ApiCallError && e.code === "CONFLICT" ? (e.details.same_as as string | undefined) : undefined;
      if (!copyOf) return fail(e, `Adding ${h.name}`);
      notify(`${h.name} falls on the same days as ${copyOf}, which is in your calendar already, so it was not added. Remove ${copyOf} first if you want this one instead.`, "info");
    }
  };

  return (
    <Section title="Find a holiday" note="Holidays of every country and religion: search by a holiday's name, a country or a religion, such as Thanksgiving, Sweden, Jewish or Diwali.">
      <form
        className="hd-search"
        onSubmit={(e) => {
          e.preventDefault();
          void find(text);
        }}
      >
        <span className="hd-find">
          <Search size={14} aria-hidden="true" />
          <input className="find" aria-label="Search the holidays" placeholder="Holiday, country or religion" value={text} onChange={(e) => setText(e.target.value)} />
        </span>
        <button className="btn" type="submit">
          Find
        </button>
      </form>
      {found && !found.items.length && <p className="muted">Nothing is called “{found.text}”. Try another spelling, the country's name or the religion.</p>}
      {found && found.items.length > 0 && (
        <div className="st-list" aria-label="Holidays found">
          {found.items.slice(0, shown).map((h) => (
            <div key={h.library_key} className="hd-line hd-found">
              <div className="st-row-words">
                <span className="hd-name">{h.name}</span>
                <span className="st-note">
                  {originWords(h, names)}
                  {h.category ? ` · ${CATEGORY_WORDS[h.category]}` : ""}
                </span>
              </div>
              <div className="st-row-control">
                {h.in_calendar ? (
                  <button className="btn ghost" onClick={() => notify(`${h.name} is in your calendar already; change or remove it above.`)}>
                    In your calendar
                  </button>
                ) : (
                  <button className="btn" onClick={() => void add(h)}>
                    Add
                  </button>
                )}
              </div>
            </div>
          ))}
          {found.items.length > shown && (
            <button className="btn ghost hd-more" onClick={() => setShown((n) => n + RESULTS * 2)}>
              Show more ({found.items.length - shown} more)
            </button>
          )}
        </div>
      )}
    </Section>
  );
}

/** "Christmas Day and New Year's Day were already in your calendar, as Christmas and New Year." */
export function sameDayWords(same: SameDayHoliday[]): string {
  const list = (xs: string[]) => (xs.length < 2 ? xs.join("") : `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}`);
  const names = list(same.map((s) => s.name));
  const as = list(same.map((s) => s.same_as));
  return `${names} ${same.length === 1 ? "was" : "were"} already in your calendar, as ${as}.`;
}

const KIND_GROUPS: [HolidayCalendar["kind"], string][] = [
  ["world", "Everywhere"],
  ["religion", "Religions"],
  ["country", "Countries"],
  ["market", "Stock markets"],
];

/** Add every holiday of one country, religion or market at once. */
function AddCalendar({ calendars, onAdded }: { calendars: HolidayCalendar[]; onAdded: () => void }) {
  const { notify, fail } = useNotices();
  const [chosen, setChosen] = useState("");
  const [optional, setOptional] = useState(false);
  const pick = calendars.find((c) => c.calendar === chosen);

  const add = async () => {
    if (!pick) return notify(calendars.length ? "Choose a country or a religion first." : "The list of countries could not be read; close Settings and open it again.");
    try {
      const r = await call("filters/add_calendar_holidays", { calendar: pick.calendar, include_optional: optional });
      const n = r.added.length;
      const parts = [
        n
          ? `${n} ${n === 1 ? "holiday" : "holidays"} of ${pick.name} ${n === 1 ? "was" : "were"} added${r.already ? `; ${r.already} ${r.already === 1 ? "was" : "were"} in your calendar already` : ""}.`
          : r.same_days.length
            ? `Nothing new was added from ${pick.name}.`
            : `Every ${optional ? "" : "public and religious "}holiday of ${pick.name} is in your calendar already.`,
      ];
      if (r.same_days.length) parts.push(sameDayWords(r.same_days));
      notify(parts.join(" "), "done");
      onAdded();
    } catch (e) {
      fail(e, `Adding the holidays of ${pick.name}`);
    }
  };

  return (
    <Section title="Add all holidays of a country or religion" note="Adds every holiday of one country, religion or stock market at once. Switch off or remove the ones you don't want.">
      <Row label="Country or religion" note={pick ? `${pick.holidays} ${pick.holidays === 1 ? "holiday" : "holidays"}, ${pick.in_calendar} in your calendar` : undefined}>
        <select className="input hd-pick" aria-label="Country or religion" value={chosen} onChange={(e) => setChosen(e.target.value)}>
          <option value="">Choose…</option>
          {KIND_GROUPS.map(([kind, label]) => (
            <optgroup key={kind} label={label}>
              {calendars
                .filter((c) => c.kind === kind)
                .map((c) => (
                  <option key={c.calendar} value={c.calendar}>
                    {c.name}
                  </option>
                ))}
            </optgroup>
          ))}
        </select>
        <button className="btn primary" onClick={() => void add()}>
          {pick ? `Add all holidays of ${pick.name}` : "Add all holidays"}
        </button>
      </Row>
      <label className="check-line">
        <input type="checkbox" checked={optional} onChange={(e) => setOptional(e.target.checked)} /> Also the days that are observed but not a day off, such as Groundhog Day or Halloween
      </label>
    </Section>
  );
}

/** A birthday, an anniversary or another yearly date of the operator's own. */
function AddOwnDate({ onAdded }: { onAdded: () => void }) {
  const { notify, fail } = useNotices();
  const [name, setName] = useState("");
  const [month, setMonth] = useState(1);
  const [day, setDay] = useState("1");
  const [since, setSince] = useState("");

  const add = async () => {
    const d = Number(day);
    if (!name.trim()) return notify("Give the date a name first, such as Anna's birthday or Our wedding anniversary.");
    if (!Number.isInteger(d) || d < 1 || d > new Date(2000, month, 0).getDate()) return notify(`${MONTHS[month - 1]} has no day ${day || "0"}.`);
    if (since && !/^\d{4}$/.test(since)) return notify("The first year is a year such as 1985, or empty for every year.");
    try {
      await call("filters/create_holiday", {
        holiday: { name: name.trim(), source: since ? "personal" : "custom", month, day: d, since_year: since ? Number(since) : null },
      });
      notify(`${name.trim()} was added to your calendar.`, "done");
      setName("");
      setSince("");
      onAdded();
    } catch (e) {
      fail(e, `Adding ${name.trim()}`);
    }
  };

  return (
    <Section title="Add your own date" note="Birthdays, anniversaries or any day that comes back every year. Its photos can then be found and grouped like a holiday's.">
      <Row label="Name">
        <input className="input st-wide" aria-label="Name of your date" placeholder="Anna's birthday" value={name} onChange={(e) => setName(e.target.value)} />
      </Row>
      <Row label="Day">
        <DayPicker month={month} day={day} onMonth={setMonth} onDay={setDay} />
      </Row>
      <Row label="Since" note="The year it started, such as a birth year or a wedding year; empty for every year.">
        <input className="input st-small" aria-label="Since year" inputMode="numeric" placeholder="Every year" value={since} onChange={(e) => setSince(e.target.value)} />
      </Row>
      <div className="hd-buttons">
        <button className="btn primary" onClick={() => void add()}>
          Add date
        </button>
      </div>
    </Section>
  );
}
