/**
 * The controls of one filter line, shared by the filter bar's drop-downs and the filter window.
 * Every editor starts with the Is / is not switch; "is not" shows in red (Spec 7, Filter window).
 * onChange(null) removes the rule.
 */
import { useEffect, useState, type ReactNode } from "react";
import { Plus, X } from "lucide-react";
import { call } from "../api/client";
import { COLOURS, DATE_FLAGS, ISSUE_WORDS, LIBRARY_NAMES, RULE_WORDS } from "../api/filters";
import type { ColourLabel, DateRange, FilterRule, IssueKind, ReviewStatus, RuleKind } from "../api/types";
import { NEW_PERSON, NewPersonField } from "../people/NewPerson";
import { usePeople } from "../people/people";
import { HOLIDAYS_CHANGED } from "../settings/holidaysFeature";

interface Props {
  kind: RuleKind;
  rule: FilterRule | undefined;
  onChange: (rule: FilterRule | null) => void;
  /** Given (filter window), "Add another <filter> rule" starts a second rule of this kind, joined with and. */
  onAddAnother?: () => void;
}

/** The date sources and rules that can accept a date (DateSource). */
const ACCEPTED_BY = ["camera", "iptc", "xmp", "video", "gps", "sidecar", "filename", "folder", "neighbours", "os", "operator"];
const STATUS_KEYWORDS = ["Wrong Dates", "To Be Indexed", "Import Files"];

const REVIEW_STATUSES: ReviewStatus[] = ["Pending", "Corrected", "Reorganized", "Approved", "NoDate", "Archived"];

function toggle<T>(list: T[] | undefined, v: T): T[] {
  const l = list ?? [];
  return l.includes(v) ? l.filter((x) => x !== v) : [...l, v];
}

function Pills<T extends string | number>({ options, chosen, onToggle, words }: {
  options: T[];
  chosen: T[];
  onToggle: (v: T) => void;
  words?: (v: T) => ReactNode;
}) {
  return (
    <div className="pills">
      {options.map((o) => (
        <button key={String(o)} className={`pill${chosen.includes(o) ? " on" : ""}`} aria-pressed={chosen.includes(o)} onClick={() => onToggle(o)}>
          {words ? words(o) : String(o)}
        </button>
      ))}
    </div>
  );
}

function useOptions<T>(load: () => Promise<T[]>, deps: unknown[]): T[] {
  const [items, setItems] = useState<T[]>([]);
  useEffect(() => {
    let live = true;
    load()
      .then((x) => live && setItems(x))
      .catch(() => live && setItems([]));
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
  return items;
}

export function RuleEditor({ kind, rule, onChange, onAddAnother }: Props) {
  const base: FilterRule = rule ?? { type: "rule", kind };
  const set = (patch: Partial<FilterRule>) => onChange({ ...base, ...patch, type: "rule", kind });
  const negate = !!base.negate;

  return (
    <div className="rule-editor" onKeyDown={(e) => e.stopPropagation()}>
      <div className="rule-top">
        <strong>{RULE_WORDS[kind]}</strong>
        <div className="seg" role="group" aria-label="Is or is not">
          <button className={!negate ? "on" : ""} aria-pressed={!negate} onClick={() => set({ negate: false })}>
            is
          </button>
          <button className={negate ? "on not" : ""} aria-pressed={negate} onClick={() => set({ negate: true })}>
            is not
          </button>
        </div>
      </div>
      <Body kind={kind} rule={base} set={set} isSet={!!rule} />
      {(rule || onAddAnother) && (
        <div className="rule-foot">
          {onAddAnother && (
            <button className="link add-link" onClick={onAddAnother}>
              <Plus size={13} aria-hidden="true" /> Add another {RULE_WORDS[kind].toLowerCase()} rule
            </button>
          )}
          <span className="spacer" />
          {rule && (
            <button className="link remove-rule" onClick={() => onChange(null)}>
              Remove rule
            </button>
          )}
        </div>
      )}
    </div>
  );
}

function Body({ kind, rule, set, isSet }: { kind: RuleKind; rule: FilterRule; set: (p: Partial<FilterRule>) => void; isSet: boolean }) {
  switch (kind) {
    case "date_window":
      return <DateEditor rule={rule} set={set} />;
    case "years": {
      const now = new Date().getFullYear();
      const years = Array.from({ length: 12 }, (_, i) => now - i);
      return (
        <>
          <Pills options={years} chosen={rule.years ?? []} onToggle={(y) => set({ years: toggle(rule.years, y) })} />
          <YearInput onAdd={(y) => set({ years: toggle(rule.years, y) })} />
        </>
      );
    }
    case "rating": {
      const g = rule.number_ranges?.[0];
      const picks: [string, number, number | null][] = [
        ["5 stars", 5, 5],
        ["4 or more", 4, null],
        ["3 or more", 3, null],
        ["1 or more", 1, null],
        ["Not rated", 0, 0],
      ];
      return (
        <div className="pills">
          {picks.map(([w, min, max]) => {
            const on = g?.min === min && (g?.max ?? null) === max;
            return (
              <button key={w} className={`pill${on ? " on" : ""}`} aria-pressed={on} onClick={() => set({ number_ranges: [{ min, max }] })}>
                {w}
              </button>
            );
          })}
        </div>
      );
    }
    case "colour_label":
      return (
        <Pills<ColourLabel | "none">
          options={[...COLOURS, "none"]}
          chosen={rule.labels ?? []}
          onToggle={(c) => set({ labels: toggle(rule.labels, c) })}
          words={(c) => (c === "none" ? "No label" : c)}
        />
      );
    case "favourite":
    case "red_x":
    case "date_conflict":
      return (
        <div className="pills">
          <button className={`pill${isSet && !rule.negate ? " on" : ""}`} aria-pressed={isSet && !rule.negate} onClick={() => set({ negate: false })}>
            Yes
          </button>
          <button className={`pill${isSet && rule.negate ? " on" : ""}`} aria-pressed={isSet && !!rule.negate} onClick={() => set({ negate: true })}>
            No
          </button>
        </div>
      );
    case "issue":
      return (
        <Pills<IssueKind>
          options={Object.keys(ISSUE_WORDS) as IssueKind[]}
          chosen={rule.issues ?? []}
          onToggle={(i) => set({ issues: toggle(rule.issues, i) })}
          words={(i) => ISSUE_WORDS[i]}
        />
      );
    case "date_level":
      return <Pills options={[1, 2, 3, 4, 5]} chosen={rule.levels ?? []} onToggle={(l) => set({ levels: toggle(rule.levels, l) })} words={(l) => `Level ${l}`} />;
    case "review_status":
      return <Pills options={REVIEW_STATUSES} chosen={rule.statuses ?? []} onToggle={(s) => set({ statuses: toggle(rule.statuses, s) })} />;
    case "original_folder":
      return <FolderEditor rule={rule} set={set} />;
    case "tag":
      return <TagEditor rule={rule} set={set} />;
    case "in_album":
      return <AlbumEditor rule={rule} set={set} />;
    case "camera":
      return <WordsEditor values={rule.cameras ?? []} placeholder="Camera model, such as iPhone XS" onChange={(cameras) => set({ cameras })} />;
    case "text":
      return <TextInput value={rule.text ?? ""} placeholder="Words in a tag, caption or file name" onChange={(text) => set({ text })} />;
    case "gps_area":
      return <PlaceEditor rule={rule} set={set} />;
    case "import_session":
      return <SessionEditor rule={rule} set={set} />;
    case "holidays":
      return <HolidayEditor rule={rule} set={set} />;
    case "owner":
      return <OwnerEditor rule={rule} set={set} />;
    case "library":
      return <LibraryEditor rule={rule} set={set} />;
    case "date_flag":
      return <Pills<IssueKind> options={DATE_FLAGS} chosen={rule.issues ?? []} onToggle={(i) => set({ issues: toggle(rule.issues, i) })} words={(i) => ISSUE_WORDS[i]} />;
    case "accepted_by":
      return (
        <Pills<string>
          options={ACCEPTED_BY}
          chosen={rule.words ?? []}
          onToggle={(w) => set({ words: toggle(rule.words, w) })}
          words={(w) => w[0].toUpperCase() + w.slice(1)}
        />
      );
    case "status_keyword":
      return (
        <>
          <Pills<string> options={STATUS_KEYWORDS} chosen={rule.words ?? []} onToggle={(w) => set({ words: toggle(rule.words, w) })} />
          <WordsEditor
            values={(rule.words ?? []).filter((w) => !STATUS_KEYWORDS.includes(w))}
            placeholder="Another keyword, such as Scanned"
            onChange={(more) => set({ words: [...(rule.words ?? []).filter((w) => STATUS_KEYWORDS.includes(w)), ...more] })}
          />
        </>
      );
    case "folder_reliability":
    case "folder_photos":
    case "date_score": {
      const g = rule.number_ranges?.[0] ?? { min: null, max: null };
      return (
        <div className="row-gap">
          <label>
            From <input className="input num" type="number" value={g.min ?? ""} onChange={(e) => set({ number_ranges: [{ ...g, min: e.target.value === "" ? null : Number(e.target.value) }] })} />
          </label>
          <label>
            to <input className="input num" type="number" value={g.max ?? ""} onChange={(e) => set({ number_ranges: [{ ...g, max: e.target.value === "" ? null : Number(e.target.value) }] })} />
          </label>
          <span className="muted">{kind === "folder_photos" ? "dated photos in its folder" : kind === "folder_reliability" ? "% reliable" : ""}</span>
        </div>
      );
    }
    case "duration":
      return (
        <div className="row-gap">
          <label>
            Starting <input className="input" type="datetime-local" value={rule.start ?? ""} onChange={(e) => set({ start: e.target.value })} />
          </label>
          <label>
            for <input className="input num" type="number" min={0} value={rule.hours ?? ""} onChange={(e) => set({ hours: Number(e.target.value) })} /> hours
          </label>
        </div>
      );
    default:
      return null;
  }
}

type DateMode = "between" | "on" | "after" | "before";

/** The kind a saved range reads as; the operator's own choice wins while the editor is open. */
function modeOf(start: string | null, end: string | null): DateMode {
  if (start && end) return start === end ? "on" : "between";
  if (start) return "after";
  return end ? "before" : "between";
}

const MODE_WORDS: Record<DateMode, string> = { between: "Between", on: "On", after: "After", before: "Before" };

function DateEditor({ rule, set }: { rule: FilterRule; set: (p: Partial<FilterRule>) => void }) {
  const ranges = rule.ranges?.length ? rule.ranges : [{ start: null, end: null }];
  // Kept per range: "Between" with only a start filled must keep its End field (it used to follow
  // the values and turned into "After" as soon as the start was typed).
  const [modes, setModes] = useState<DateMode[]>(() => ranges.map((r) => modeOf(r.start, r.end)));
  const now = new Date().getFullYear();
  const update = (i: number, start: string | null, end: string | null) => {
    const next = ranges.map((r, j) => (j === i ? { start: start || null, end: end || null } : r));
    set({ ranges: next });
  };
  // The kept choice, unless the values changed elsewhere (a quick pick) so that it would hide one.
  const modeAt = (i: number): DateMode => {
    const { start, end } = ranges[i];
    const m = modes[i];
    const hides = (m === "after" && !!end) || (m === "before" && !!start) || (m === "on" && start !== end);
    return m && !hides ? m : modeOf(start, end);
  };
  const quick = (range: DateRange) => {
    setModes([modeOf(range.start, range.end)]);
    set({ ranges: [range] });
  };
  const choose = (i: number, m: DateMode) => {
    const r = ranges[i];
    setModes(ranges.map((_, j) => (j === i ? m : modeAt(j))));
    const s = r.start ?? r.end;
    if (m === "on") update(i, s, s);
    else if (m === "after") update(i, s, null);
    else if (m === "before") update(i, null, r.end ?? r.start);
    else update(i, r.start, r.end && r.end !== r.start ? r.end : null);
  };
  return (
    <div className="date-editor">
      {ranges.map((r, i) => {
        const mode = modeAt(i);
        return (
          <div key={i} className="date-range">
            <div className="seg" role="group" aria-label="Date range kind">
              {(["between", "on", "after", "before"] as DateMode[]).map((m) => (
                <button key={m} className={mode === m ? "on" : ""} aria-pressed={mode === m} onClick={() => choose(i, m)}>
                  {MODE_WORDS[m]}
                </button>
              ))}
            </div>
            {mode !== "before" && (
              <label className="date-field">
                <span className="muted small">{mode === "between" ? "Start" : "Date"}</span>
                <input
                  className="input"
                  type="date"
                  aria-label="Start"
                  value={r.start ?? ""}
                  onChange={(e) => update(i, e.target.value, mode === "on" ? e.target.value : r.end)}
                />
              </label>
            )}
            {mode === "between" && <span className="muted date-to">to</span>}
            {(mode === "between" || mode === "before") && (
              <label className="date-field">
                <span className="muted small">{mode === "between" ? "End" : "Date"}</span>
                <input className="input" type="date" aria-label="End" value={r.end ?? ""} onChange={(e) => update(i, r.start, e.target.value)} />
              </label>
            )}
            {ranges.length > 1 && (
              <button
                className="chip-x date-x"
                aria-label="Remove this date range"
                onClick={() => {
                  setModes(ranges.map((_, j) => modeAt(j)).filter((_, j) => j !== i));
                  set({ ranges: ranges.filter((_, j) => j !== i) });
                }}
              >
                <X size={16} aria-hidden="true" />
              </button>
            )}
          </div>
        );
      })}
      <button
        className="link add-link"
        onClick={() => {
          setModes([...ranges.map((_, j) => modeAt(j)), "between"]);
          set({ ranges: [...ranges, { start: null, end: null }] });
        }}
      >
        <Plus size={13} aria-hidden="true" /> Or another date range
      </button>
      <div className="pills">
        <span className="muted">Quick picks</span>
        <button className="pill" onClick={() => quick({ start: `${now}-01-01`, end: `${now}-12-31` })}>
          This year
        </button>
        <button className="pill" onClick={() => quick({ start: `${now - 1}-01-01`, end: `${now - 1}-12-31` })}>
          Last year
        </button>
        <button className="pill" onClick={() => quick({ start: null, end: "1989-12-31" })}>
          Before 1990
        </button>
      </div>
    </div>
  );
}

function YearInput({ onAdd }: { onAdd: (y: number) => void }) {
  const [text, setText] = useState("");
  return (
    <input
      className="input num"
      placeholder="Year"
      aria-label="Another year"
      value={text}
      onChange={(e) => setText(e.target.value)}
      onKeyDown={(e) => {
        if (e.key === "Enter" && /^\d{4}$/.test(text)) {
          onAdd(Number(text));
          setText("");
        }
      }}
    />
  );
}

function TextInput({ value, placeholder, onChange }: { value: string; placeholder: string; onChange: (v: string) => void }) {
  return <input className="input wide" placeholder={placeholder} aria-label={placeholder} value={value} onChange={(e) => onChange(e.target.value)} />;
}

function WordsEditor({ values, placeholder, onChange }: { values: string[]; placeholder: string; onChange: (v: string[]) => void }) {
  const [text, setText] = useState("");
  return (
    <div>
      <Pills options={values} chosen={values} onToggle={(v) => onChange(values.filter((x) => x !== v))} words={(v) => `${v} ×`} />
      <input
        className="input wide"
        placeholder={placeholder}
        aria-label={placeholder}
        value={text}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter" && text.trim()) {
            onChange([...values, text.trim()]);
            setText("");
          }
        }}
      />
    </div>
  );
}

function FolderEditor({ rule, set }: { rule: FilterRule; set: (p: Partial<FilterRule>) => void }) {
  const [parent, setParent] = useState<string | null>(null);
  const nodes = useOptions(() => call("filters/list_tree_nodes", { tree: "original_folders", parent_ref: parent, page_size: 200 }).then((p) => p.items), [parent]);
  return (
    <div>
      {parent && (
        <button className="link" onClick={() => setParent(parent.includes("/") ? `folder:${parent.slice(7, parent.lastIndexOf("/"))}` : null)}>
          ‹ Up
        </button>
      )}
      <div className="pick-list">
        {nodes.map((n) => {
          const path = n.node_ref.slice("folder:".length);
          return (
            <div key={n.node_ref} className="pick-row">
              <button className={`pill${rule.folder === path ? " on" : ""}`} onClick={() => set({ folder: path })}>
                {n.label} <span className="count">{n.count}</span>
              </button>
              {n.has_children && (
                <button className="link" onClick={() => setParent(n.node_ref)}>
                  Inside ›
                </button>
              )}
            </div>
          );
        })}
      </div>
      {rule.folder && <div className="muted small">Chosen: {rule.folder}</div>}
    </div>
  );
}

function TagEditor({ rule, set }: { rule: FilterRule; set: (p: Partial<FilterRule>) => void }) {
  const [text, setText] = useState("");
  const tags = useOptions(
    () =>
      text.trim()
        ? call("ratings/find_tags", { text: text.trim(), page_size: 30 }).then((p) => p.items)
        : call("ratings/list_tags", { page_size: 30 }).then((p) => p.items),
    [text],
  );
  return (
    <div>
      <Pills options={rule.tag_paths ?? []} chosen={rule.tag_paths ?? []} onToggle={(t) => set({ tag_paths: toggle(rule.tag_paths, t) })} words={(t) => `${t.split("|").join(" › ")} ×`} />
      <input className="input wide" placeholder="Find a tag" aria-label="Find a tag" value={text} onChange={(e) => setText(e.target.value)} />
      <div className="pills">
        {tags.map((t) => (
          <button key={t.tag_path} className={`pill${rule.tag_paths?.includes(t.tag_path) ? " on" : ""}`} onClick={() => set({ tag_paths: toggle(rule.tag_paths, t.tag_path), include_below: true })}>
            {t.name} <span className="count">{t.count}</span>
          </button>
        ))}
      </div>
    </div>
  );
}

function AlbumEditor({ rule, set }: { rule: FilterRule; set: (p: Partial<FilterRule>) => void }) {
  const albums = useOptions(() => call("albums/list_albums", { include_filter_albums: true, page_size: 200 }).then((p) => p.items), []);
  return (
    <div className="pills">
      {albums.map((a) => (
        <button key={a.album_id} className={`pill${rule.album_ids?.includes(a.album_id) ? " on" : ""}`} onClick={() => set({ album_ids: toggle(rule.album_ids, a.album_id), include_sub_albums: true })}>
          {a.name} <span className="count">{a.photo_count}</span>
        </button>
      ))}
      <button className={`pill${rule.album_ids && rule.album_ids.length === 0 ? " on" : ""}`} onClick={() => set({ album_ids: [] })}>
        In no album
      </button>
    </div>
  );
}

function PlaceEditor({ rule, set }: { rule: FilterRule; set: (p: Partial<FilterRule>) => void }) {
  const [parent, setParent] = useState<string | null>(null);
  const nodes = useOptions(() => call("filters/list_tree_nodes", { tree: "places", parent_ref: parent, page_size: 200 }).then((p) => p.items), [parent]);
  const levels = ["country", "region", "city"] as const;
  const depth = parent ? parent.slice(6).split("|").length : 0;
  return (
    <div>
      {parent && (
        <button className="link" onClick={() => setParent(depth > 1 ? `place:${parent.slice(6).split("|").slice(0, -1).join("|")}` : null)}>
          ‹ Up
        </button>
      )}
      <div className="pick-list">
        {nodes.map((n) => (
          <div key={n.node_ref} className="pick-row">
            <button
              className={`pill${rule.area?.place_name === n.label ? " on" : ""}`}
              onClick={() => set({ area: { shape: "place", place_level: levels[Math.min(depth, 2)], place_name: n.label } })}
            >
              {n.label} <span className="count">{n.count}</span>
            </button>
            {n.has_children && (
              <button className="link" onClick={() => setParent(n.node_ref)}>
                Inside ›
              </button>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}

function SessionEditor({ rule, set }: { rule: FilterRule; set: (p: Partial<FilterRule>) => void }) {
  const nodes = useOptions(() => call("filters/list_tree_nodes", { tree: "import_sessions", page_size: 100 }).then((p) => p.items), []);
  return (
    <Pills
      options={nodes.map((n) => n.node_ref.slice("session:".length))}
      chosen={rule.session_ids ?? []}
      onToggle={(s) => set({ session_ids: toggle(rule.session_ids, s) })}
      words={(s) => nodes.find((n) => n.node_ref === `session:${s}`)?.label ?? s}
    />
  );
}

/** The holidays switched on in Settings › Holidays (and any this rule already names); "Edit holiday calendar…"
 * opens that page over the Filter window, and the list follows its changes. */
function HolidayEditor({ rule, set }: { rule: FilterRule; set: (p: Partial<FilterRule>) => void }) {
  const [changes, setChanges] = useState(0);
  useEffect(() => {
    const again = () => setChanges((n) => n + 1);
    window.addEventListener(HOLIDAYS_CHANGED, again);
    return () => window.removeEventListener(HOLIDAYS_CHANGED, again);
  }, []);
  const holidays = useOptions(() => call("filters/list_holidays", { page_size: 1000 }).then((p) => p.items), [changes]);
  const chosen = rule.holiday_ids ?? [];
  const shown = holidays.filter((h) => h.enabled || chosen.includes(h.holiday_id));
  const edit = () => window.dispatchEvent(new CustomEvent("pyphoto:menu", { detail: "settings.holidays" }));
  return (
    <div>
      <Pills
        options={shown.map((h) => h.holiday_id)}
        chosen={chosen}
        onToggle={(h) => set({ holiday_ids: toggle(rule.holiday_ids, h) })}
        words={(h) => {
          const x = holidays.find((y) => y.holiday_id === h);
          return x ? (x.enabled ? x.name : `${x.name} (switched off)`) : String(h);
        }}
      />
      {!shown.length && <div className="muted small">No holidays are switched on. Choose them in your holiday calendar.</div>}
      <button className="btn ghost small" onClick={edit}>
        Edit holiday calendar…
      </button>
    </div>
  );
}

/** Whose photos (CC-004, D-39): one or more people; "is not" leaves their photos out. "New person…" adds someone and picks them. */
function OwnerEditor({ rule, set }: { rule: FilterRule; set: (p: Partial<FilterRule>) => void }) {
  const { people } = usePeople();
  const [adding, setAdding] = useState(false);
  const chosen = rule.person_ids ?? [];
  return (
    <div>
      <div className="pills">
        {people.map((p) => (
          <button key={p.person_id} className={`pill${chosen.includes(p.person_id) ? " on" : ""}`} aria-pressed={chosen.includes(p.person_id)} onClick={() => set({ person_ids: toggle(rule.person_ids, p.person_id) })}>
            {p.name}
          </button>
        ))}
        <button className="pill" onClick={() => setAdding(true)}>
          {NEW_PERSON}
        </button>
      </div>
      {adding && (
        <NewPersonField
          onCancel={() => setAdding(false)}
          onAdded={(p) => {
            setAdding(false);
            if (!chosen.includes(p.person_id)) set({ person_ids: [...chosen, p.person_id] });
          }}
        />
      )}
    </div>
  );
}

/** Library: the sources photos were imported from (CC-011), such as Laptop or Picasa. */
function LibraryEditor({ rule, set }: { rule: FilterRule; set: (p: Partial<FilterRule>) => void }) {
  const sources = useOptions(() => call("imports/list_import_sources", { page_size: 200 }).then((p) => p.items), []);
  sources.forEach((x) => LIBRARY_NAMES.set(x.root_id, x.name));
  return (
    <div>
      <Pills
        options={sources.map((x) => x.root_id)}
        chosen={rule.root_ids ?? []}
        onToggle={(id) => set({ root_ids: toggle(rule.root_ids, id) })}
        words={(id) => sources.find((x) => x.root_id === id)?.name ?? `Library ${id}`}
      />
      {!sources.length && <div className="muted small">No libraries yet: they are the sources you import from.</div>}
    </div>
  );
}
