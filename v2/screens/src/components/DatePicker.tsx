/**
 * The date picker for setting a photo's date: a day, a month or only a year.
 *
 * How exact: Day, Month or Year. Under it a calendar that drills down like a good OS calendar:
 * - Year: twelve years (a decade and its neighbours), ‹ › a decade at a time, and a year box
 *   beside them (typing 1988 jumps there).
 * - Month: the year at the top (‹ › a year; click it for the years), then twelve months.
 * - Day: the month and the year at the top (click either to choose another), then the days.
 * Any year is two or three clicks away. A text box takes 2019-06-16, 2019-06 or 2019 for people who
 * prefer typing, and stays in step with the calendar.
 *
 * The value given back is "YYYY-MM-DD", "YYYY-MM" or "YYYY" with its exactness, or "" while no whole
 * date is chosen. Years run from 1800 to next year.
 *
 * With onUnknown, a fourth choice beside Day, Month and Year: "Date unknown", with "About when?":
 * Before 1900, Old photo (before 1950) or No idea at all (CC-082). The photo is then settled on purpose.
 *
 * Keys: arrows move, Page Up and Page Down page, Enter picks, Esc closes the calendar (and, with the
 * calendar closed, leaves the text box: onCancel). Keys typed here never reach the windows underneath
 * (state/keyScope.ts, keepsOwnKeys).
 */
import { CalendarDays, ChevronLeft, ChevronRight } from "lucide-react";
import { useEffect, useMemo, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import type { DateUnknown } from "../api/types";
import { UNKNOWN_CHOICES } from "../api/filters";

export type DatePrecision = "day" | "month" | "year";

export const FIRST_YEAR = 1800;
/** The latest year a photo can have: next year (a camera clock a little ahead is common). */
export function lastYear(): number {
  return new Date().getFullYear() + 1;
}

const pad = (n: number) => String(n).padStart(2, "0");
const daysIn = (y: number, m: number) => new Date(Date.UTC(y, m + 1, 0)).getUTCDate();

/** "2019-06-16", "2019-6-1", "2019-06" or "2019" as a whole date within the years allowed; else null. */
export function readDate(text: string): { value: string; precision: DatePrecision } | null {
  const m = /^(\d{4})(?:-(\d{1,2}))?(?:-(\d{1,2}))?$/.exec(text.trim());
  if (!m) return null;
  const y = Number(m[1]);
  if (y < FIRST_YEAR || y > lastYear()) return null;
  if (m[2] === undefined) return { value: m[1], precision: "year" };
  const mo = Number(m[2]);
  if (mo < 1 || mo > 12) return null;
  if (m[3] === undefined) return { value: `${m[1]}-${pad(mo)}`, precision: "month" };
  const d = Number(m[3]);
  if (d < 1 || d > daysIn(y, mo - 1)) return null;
  return { value: `${m[1]}-${pad(mo)}-${pad(d)}`, precision: "day" };
}

interface Spot {
  y: number;
  m: number; // 0-11
  d: number;
}

function spotOf(text: string | null | undefined): Spot | null {
  if (!text) return null;
  const r = /^(\d{4})(?:-(\d\d))?(?:-(\d\d))?/.exec(text);
  if (!r) return null;
  return clampSpot({ y: Number(r[1]), m: r[2] ? Number(r[2]) - 1 : 0, d: r[3] ? Number(r[3]) : 1 });
}

function clampSpot(s: Spot): Spot {
  const y = Math.min(lastYear(), Math.max(FIRST_YEAR, s.y));
  const m = Math.min(11, Math.max(0, s.m));
  return { y, m, d: Math.min(daysIn(y, m), Math.max(1, s.d)) };
}

const ORDER: Record<DatePrecision, number> = { year: 0, month: 1, day: 2 };

function valueAt(s: Spot, p: DatePrecision): string {
  if (p === "year") return String(s.y);
  if (p === "month") return `${s.y}-${pad(s.m + 1)}`;
  return `${s.y}-${pad(s.m + 1)}-${pad(s.d)}`;
}

/** The first day of the week for the user's language: 0 Sunday, 1 Monday. */
function weekStart(): number {
  try {
    const loc = new Intl.Locale(navigator.language) as Intl.Locale & { weekInfo?: { firstDay: number }; getWeekInfo?: () => { firstDay: number } };
    const first = loc.getWeekInfo?.().firstDay ?? loc.weekInfo?.firstDay;
    return first === 1 ? 1 : 0;
  } catch {
    return 0;
  }
}

const monthName = (m: number, style: "short" | "long") => new Intl.DateTimeFormat(undefined, { month: style, timeZone: "UTC" }).format(new Date(Date.UTC(2000, m, 1)));
const dayWords = (s: Spot) => new Intl.DateTimeFormat(undefined, { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" }).format(new Date(Date.UTC(s.y, s.m, s.d)));

interface Props {
  precision: DatePrecision;
  /** "YYYY-MM-DD", "YYYY-MM", "YYYY" or "" (nothing chosen yet). */
  value: string;
  onChange: (value: string, precision: DatePrecision) => void;
  /** The photo's current or suggested date: the calendar opens there when nothing is chosen. */
  near?: string | null;
  /** The text box's name. */
  label?: string;
  autoFocus?: boolean;
  /** Enter in the text box. */
  onSubmit?: () => void;
  /** Esc in the text box with the calendar closed. */
  onCancel?: () => void;
  className?: string;
  /** "Date unknown" chosen (CC-082), or null; shown only with onUnknown. */
  unknown?: DateUnknown | null;
  /** Offers "Date unknown": called with the answer, or null when Day, Month or Year is chosen again. */
  onUnknown?: (about: DateUnknown | null) => void;
}

export function DatePicker({ precision, value, onChange, near, label = "The date", autoFocus, onSubmit, onCancel, className, unknown = null, onUnknown }: Props) {
  const [text, setText] = useState(value);
  const [open, setOpen] = useState(true);
  const [cur, setCur] = useState<Spot>(() => spotOf(value) ?? spotOf(near) ?? clampSpot({ y: new Date().getFullYear(), m: new Date().getMonth(), d: new Date().getDate() }));
  // With no date to start from, the year is the thing to find first.
  const [view, setView] = useState<DatePrecision>(() => (spotOf(value) || spotOf(near) ? precision : "year"));
  const [yearText, setYearText] = useState("");
  const [note, setNote] = useState<string | null>(null);
  const root = useRef<HTMLDivElement>(null);
  const textBox = useRef<HTMLInputElement>(null);
  const focusCell = useRef(false);
  const last = lastYear();
  const limitNote = `Choose a year from ${FIRST_YEAR} to ${last}.`;

  // Opened to type in (the D key): the date there is selected, so typing replaces it.
  const replaceByTyping = useRef(!!autoFocus);
  useEffect(() => {
    if (!replaceByTyping.current) return;
    replaceByTyping.current = false;
    textBox.current?.select();
  }, [text]);

  // The value changed from outside (a new photo, a reset): the text box and calendar follow it.
  useEffect(() => {
    if (value === (readDate(text)?.value ?? "")) return;
    setText(value);
    if (document.activeElement === textBox.current) replaceByTyping.current = true;
    const s = spotOf(value);
    if (s) setCur(s);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value]);

  // After a key or a pick in the calendar, the keyboard stays on the chosen cell.
  useEffect(() => {
    if (!focusCell.current) return;
    focusCell.current = false;
    root.current?.querySelector<HTMLElement>('[data-cursor="true"]')?.focus();
  }, [cur, view, open]);

  const emit = (v: string, p: DatePrecision) => {
    setText(v);
    setNote(null);
    onChange(v, p);
  };

  const setExactness = (p: DatePrecision) => {
    const r = readDate(text);
    const v = r && ORDER[r.precision] >= ORDER[p] ? r.value.slice(0, p === "year" ? 4 : p === "month" ? 7 : 10) : "";
    setView(p);
    setOpen(true);
    emit(v, p);
  };

  const typed = (t: string) => {
    setText(t);
    const r = readDate(t);
    if (r) {
      setNote(null);
      const s = spotOf(r.value);
      if (s) setCur(s);
      setView(r.precision);
      onChange(r.value, r.precision);
      return;
    }
    const y = /^(\d{4})/.exec(t.trim());
    setNote(y && (Number(y[1]) < FIRST_YEAR || Number(y[1]) > last) ? limitNote : null);
    onChange("", precision);
  };

  /** Move the cursor; at the limits it stays and says why. */
  const moveTo = (s: Spot) => {
    if (s.y < FIRST_YEAR || s.y > last) {
      setNote(limitNote);
      return;
    }
    setNote(null);
    setCur(clampSpot(s));
  };
  const addMonths = (n: number) => {
    const t = cur.y * 12 + cur.m + n;
    const y = Math.floor(t / 12);
    const m = t - y * 12;
    moveTo({ y, m, d: Math.min(cur.d, y >= FIRST_YEAR && y <= last ? daysIn(y, m) : 28) });
  };
  const addDays = (n: number) => {
    const dt = new Date(Date.UTC(cur.y, cur.m, cur.d + n));
    moveTo({ y: dt.getUTCFullYear(), m: dt.getUTCMonth(), d: dt.getUTCDate() });
  };
  const step = (n: number) => {
    if (view === "day") addDays(n);
    else if (view === "month") addMonths(n);
    else moveTo({ ...cur, y: cur.y + n });
  };
  const page = (n: number) => {
    if (view === "day") addMonths(n);
    else if (view === "month") addMonths(12 * n);
    else moveTo({ ...cur, y: cur.y + 10 * n });
  };

  /** A cell picked: the finest the date needs gives the value; a coarser one drills down. */
  const pick = (s: Spot) => {
    const at = clampSpot(s);
    setCur(at);
    focusCell.current = true;
    if (ORDER[view] >= ORDER[precision]) {
      emit(valueAt(at, precision), precision);
      return;
    }
    setView(view === "year" ? "month" : "day");
  };

  const up = (to: DatePrecision) => {
    focusCell.current = true;
    setView(to);
  };

  const gridKeys = (e: KeyboardEvent) => {
    const across = view === "day" ? 7 : 4;
    let handled = true;
    if (e.key === "ArrowLeft") step(-1);
    else if (e.key === "ArrowRight") step(1);
    else if (e.key === "ArrowUp") step(-across);
    else if (e.key === "ArrowDown") step(across);
    else if (e.key === "PageUp") page(-1);
    else if (e.key === "PageDown") page(1);
    else if (e.key === "Enter" || e.key === " ") pick(cur);
    else handled = false;
    if (handled) {
      e.preventDefault();
      focusCell.current = true;
    }
  };

  const rootKeys = (e: KeyboardEvent) => {
    e.stopPropagation(); // the windows underneath never see keys typed here
    if (e.key === "Escape") {
      e.preventDefault();
      if (open) {
        setOpen(false);
        textBox.current?.focus();
      } else onCancel?.();
    }
  };

  const decade = Math.floor(cur.y / 10) * 10;
  const firstDay = useMemo(weekStart, []);
  const weekdays = useMemo(() => {
    const f = new Intl.DateTimeFormat(undefined, { weekday: "short", timeZone: "UTC" });
    // 2023-01-01 was a Sunday.
    return Array.from({ length: 7 }, (_, i) => f.format(new Date(Date.UTC(2023, 0, 1 + ((i + firstDay) % 7)))));
  }, [firstDay]);
  const chosen = spotOf(readDate(text)?.value);
  const isChosen = (s: Spot, at: DatePrecision) =>
    !!chosen && ORDER[at] <= ORDER[precision] && chosen.y === s.y && (at === "year" || chosen.m === s.m) && (at !== "day" || chosen.d === s.d);

  const cell = (key: string | number, s: Spot, at: DatePrecision, words: string, aria: string, extra = "") => {
    const here = at === "year" ? s.y === cur.y : at === "month" ? s.m === cur.m : s.d === cur.d;
    return (
      <button
        key={key}
        type="button"
        role="gridcell"
        className={`dp-cell${here ? " cursor" : ""}${isChosen(s, at) ? " chosen" : ""}${extra}`}
        aria-label={aria}
        aria-selected={isChosen(s, at)}
        tabIndex={here ? 0 : -1}
        data-cursor={here ? "true" : undefined}
        onClick={() => pick(s)}
      >
        {words}
      </button>
    );
  };

  let head: ReactNode;
  let cells: ReactNode;
  let across = 4;
  if (view === "year") {
    head = (
      <>
        <button type="button" className="icon-btn" aria-label="Earlier years" title="Earlier years (Page Up)" onClick={() => moveTo({ ...cur, y: cur.y - 10 })}>
          <ChevronLeft size={15} aria-hidden="true" />
        </button>
        <span className="dp-title">
          {decade} – {decade + 9}
        </span>
        <button type="button" className="icon-btn" aria-label="Later years" title="Later years (Page Down)" onClick={() => moveTo({ ...cur, y: cur.y + 10 })}>
          <ChevronRight size={15} aria-hidden="true" />
        </button>
        <input
          className="input dp-year-box"
          aria-label="Type a year"
          placeholder="Year"
          inputMode="numeric"
          maxLength={4}
          value={yearText}
          onChange={(e) => {
            const t = e.target.value.replace(/\D/g, "").slice(0, 4);
            setYearText(t);
            if (t.length === 4) moveTo({ ...cur, y: Number(t) });
            else setNote(null);
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter" && yearText.length === 4) {
              e.preventDefault();
              const y = Number(yearText);
              if (y < FIRST_YEAR || y > last) setNote(limitNote);
              else {
                setYearText("");
                pick({ ...cur, y });
              }
            }
          }}
        />
      </>
    );
    cells = Array.from({ length: 12 }, (_, i) => {
      const y = decade - 1 + i;
      if (y < FIRST_YEAR || y > last) return <span key={y} className="dp-cell blank" aria-hidden="true" />;
      return cell(y, { ...cur, y }, "year", String(y), String(y), i === 0 || i === 11 ? " other" : "");
    });
  } else if (view === "month") {
    head = (
      <>
        <button type="button" className="icon-btn" aria-label="Year before" title="Year before (Page Up)" onClick={() => addMonths(-12)}>
          <ChevronLeft size={15} aria-hidden="true" />
        </button>
        <button type="button" className="dp-title link" aria-label={`${cur.y}, choose another year`} title="Choose another year" onClick={() => up("year")}>
          {cur.y}
        </button>
        <button type="button" className="icon-btn" aria-label="Year after" title="Year after (Page Down)" onClick={() => addMonths(12)}>
          <ChevronRight size={15} aria-hidden="true" />
        </button>
      </>
    );
    cells = Array.from({ length: 12 }, (_, m) => cell(m, { ...cur, m }, "month", monthName(m, "short"), `${monthName(m, "long")} ${cur.y}`));
  } else {
    across = 7;
    const lead = (new Date(Date.UTC(cur.y, cur.m, 1)).getUTCDay() - firstDay + 7) % 7;
    head = (
      <>
        <button type="button" className="icon-btn" aria-label="Month before" title="Month before (Page Up)" onClick={() => addMonths(-1)}>
          <ChevronLeft size={15} aria-hidden="true" />
        </button>
        <span className="dp-title">
          <button type="button" className="link" aria-label={`${monthName(cur.m, "long")}, choose another month`} title="Choose another month" onClick={() => up("month")}>
            {monthName(cur.m, "long")}
          </button>{" "}
          <button type="button" className="link" aria-label={`${cur.y}, choose another year`} title="Choose another year" onClick={() => up("year")}>
            {cur.y}
          </button>
        </span>
        <button type="button" className="icon-btn" aria-label="Month after" title="Month after (Page Down)" onClick={() => addMonths(1)}>
          <ChevronRight size={15} aria-hidden="true" />
        </button>
      </>
    );
    cells = [
      ...weekdays.map((w) => (
        <span key={`w${w}`} className="dp-weekday" aria-hidden="true">
          {w}
        </span>
      )),
      ...Array.from({ length: lead }, (_, i) => <span key={`b${i}`} className="dp-cell blank" aria-hidden="true" />),
      ...Array.from({ length: daysIn(cur.y, cur.m) }, (_, i) => {
        const s = { ...cur, d: i + 1 };
        return cell(`d${i}`, s, "day", String(i + 1), dayWords(s));
      }),
    ];
  }

  const seg = (
    <div className="seg dp-exact" role="group" aria-label="How exact">
      {(["day", "month", "year"] as const).map((p) => (
        <button
          key={p}
          type="button"
          className={!unknown && precision === p ? "on" : ""}
          aria-pressed={!unknown && precision === p}
          onClick={() => {
            if (unknown) onUnknown?.(null);
            setExactness(p);
          }}
        >
          {p[0].toUpperCase() + p.slice(1)}
        </button>
      ))}
      {onUnknown && (
        <button type="button" className={unknown ? "on" : ""} aria-pressed={!!unknown} onClick={() => onUnknown(unknown ?? "before_1950")}>
          Date unknown
        </button>
      )}
    </div>
  );

  if (unknown) {
    return (
      <div ref={root} className={`date-picker${className ? ` ${className}` : ""}`} onKeyDown={rootKeys}>
        <div className="dp-line">{seg}</div>
        <fieldset className="dp-unknown answers">
          <legend>About when?</legend>
          {UNKNOWN_CHOICES.map((c) => (
            <label key={c.about} className={`answer${unknown === c.about ? " picked" : ""}`}>
              <input type="radio" name="dp-unknown" checked={unknown === c.about} onChange={() => onUnknown?.(c.about)} />
              <span className="answer-text">
                <strong>{c.words}</strong>
                <span className="muted">{c.hint}</span>
              </span>
            </label>
          ))}
        </fieldset>
      </div>
    );
  }

  return (
    <div ref={root} className={`date-picker${className ? ` ${className}` : ""}`} onKeyDown={rootKeys}>
      <div className="dp-line">
        {seg}
        <input
          ref={textBox}
          className="input dp-text"
          aria-label={label}
          autoFocus={autoFocus}
          placeholder={precision === "year" ? "1988" : precision === "month" ? "1988-07" : "1988-07-14"}
          title="Or type it: 1988-07-14, 1988-07 or 1988"
          value={text}
          onChange={(e) => typed(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && onSubmit) {
              e.preventDefault();
              onSubmit();
            }
          }}
        />
        <button
          type="button"
          className={`icon-btn${open ? " on" : ""}`}
          aria-label={open ? "Hide the calendar" : "Show the calendar"}
          title={open ? "Hide the calendar" : "Show the calendar"}
          aria-expanded={open}
          onClick={() => setOpen((o) => !o)}
        >
          <CalendarDays size={15} aria-hidden="true" />
        </button>
      </div>
      {open && (
        <div className="dp-calendar">
          <div className="dp-head">{head}</div>
          <div
            className={`dp-grid ${view}`}
            role="grid"
            aria-label={view === "year" ? "Years" : view === "month" ? "Months" : "Days"}
            style={{ gridTemplateColumns: `repeat(${across}, 1fr)` }}
            onKeyDown={gridKeys}
          >
            {cells}
          </div>
        </div>
      )}
      {note && (
        <div className="dp-note" role="status">
          {note}
        </div>
      )}
    </div>
  );
}
