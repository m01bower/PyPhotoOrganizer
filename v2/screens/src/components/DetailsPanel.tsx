/**
 * The details panel on the right (Spec 7, Details panel), in the operator's order (CC-073), so the common case
 * needs no scrolling:
 * - the photo, with its marks (stars, colour, Favourite, red X) on a bar right under the picture;
 * - its Title and Caption (Enter in a grid puts the cursor in the Title);
 * - Date: open only while the date still needs checking (or is being changed), folded when settled, the date
 *   in its heading; the Issues box under it only when there is an open issue;
 * - Location, Tags, Albums, Copies and Information (was "File and camera"), each folded at first with a
 *   summary in its heading. Quick edits are no longer here (CC-081): they are in the right-click menu, the keys
 *   (E, R, U) and the tool bar under the photos (components/ToolBar.tsx);
 * - "All file information…" (I) at the very bottom.
 * Several photos chosen: the same order; the Title, Tags and Date go on all of them ("3 of 10 already have a
 * title" and a question before replacing), the marks too, each with Undo.
 */
import { useTagsOn } from "../settings/holidaysFeature";
import { useLibraryVersion } from "../state/changes";
import { TitleFields } from "./TitleCaption";
import { FileInfoWindow } from "./FileInfoWindow";
import { tagPathOf, tagShown } from "./TagDialog";
import { Check, ExternalLink, FileWarning, Info, Heart, Maximize2, MousePointerClick, Plus, Star, X, ZoomIn, ZoomOut } from "lucide-react";
import { useCallback, useEffect, useState, useSyncExternalStore } from "react";
import { call, photoImage } from "../api/client";
import { placeWords } from "../api/placeWords";
import { dateSourceWords, sureWords } from "../api/dateWords";
import { COLOURS, plainDate, sortIssues, UNKNOWN_WORDS } from "../api/filters";
import type { ColourLabel, DateFound, DateUnknown, EditList, PhotoAlbum, PhotoDetail, PhotoSummary, TakenDate } from "../api/types";
import { useNotices } from "../state/notices";
import { photoStore, usePhotoStoreVersion } from "../state/photoStore";
import type { Ask } from "../state/useAsk";
import type { Marks } from "../state/useMarks";
import { DATE_ISSUES, IssuesBox, IssuesSummary, parseAnswer, photoDateWords, takenWords, type IssueNav } from "./IssuesBox";
import { cameFromWords } from "../api/dateWords";
import { COLOUR_HEX, LEVEL_NAMES, RedX, waitingLevel } from "./PhotoCell";
import { CorrectDatesDialog, useDateUnknown } from "./CorrectDates";
import { Section } from "./Section";
import { DatePicker, type DatePrecision } from "./DatePicker";
import { SimilarAgain } from "../similar/SimilarAgain";
import { PhotoFileLinks } from "./OpenFiles";
import { undoOfLastEdit } from "../edit/editUndo";
import { reasonsWords } from "../state/failureWords";
import { inTurn } from "../state/pending";
import { openOwnWindow } from "../viewer/ownWindow";
import { stackStore } from "../similar/stacks";

interface Props {
  ids: number[];
  focus: number | null;
  marks: Marks;
  onOpenLarge: (id: number) => void;
  onNextIssue: () => void;
  /** Photos whose details changed in the engine (a date fixed): reload them. */
  onChanged: (ids: number[]) => void;
  compact?: boolean;
  /** Where the photo sits among the photos with issues ("4 of 13"), with steps back and on. */
  issueNav?: IssueNav | null;
  /** In the large view: no preview, marks or quick edits (the view's own bars hold them). */
  inLarge?: boolean;
  /** The date choice asked for from outside (D in the grid and the large view): a date question in the Issues
   * box opens on Another date; otherwise Correct date opens in the Dates section. Done once (state/useAsk.ts). */
  datesAsk?: Ask;
  /** Enter was pressed in a grid (CC-073): the cursor goes to the Title, once. */
  titleAsk?: Ask;
}

/** Run a Photo Review command (COMMAND_HOMES) from a button here: it acts on the selection. */
export function runMenu(command: string): void {
  window.dispatchEvent(new CustomEvent("pyphoto:menu", { detail: command }));
}

export function Stars({ value, onSet, label = "Stars" }: { value: number; onSet: (n: number) => void; label?: string }) {
  return (
    <div className="stars" role="group" aria-label={label}>
      {[1, 2, 3, 4, 5].map((n) => (
        <button
          key={n}
          className={`star${n <= value ? " on" : ""}`}
          aria-label={`${n} star${n === 1 ? "" : "s"}`}
          aria-pressed={n <= value}
          onClick={() => onSet(n === value ? 0 : n)}
        >
          <Star size={16} fill={n <= value ? "currentColor" : "none"} aria-hidden="true" />
        </button>
      ))}
    </div>
  );
}

export function Colours({ value, onSet }: { value: ColourLabel | null | undefined; onSet: (c: ColourLabel | null) => void }) {
  return (
    <div className="colours" role="group" aria-label="Colour label">
      {COLOURS.map((c) => (
        <button
          key={c}
          className={`colour${value === c ? " on" : ""}`}
          style={{ background: COLOUR_HEX[c] }}
          aria-label={c}
          aria-pressed={value === c}
          title={c}
          onClick={() => onSet(value === c ? null : c)}
        />
      ))}
    </div>
  );
}

/** The quick edits on the photos given: Quick Fix and Rotate at once (with Undo), the rest in the edit view. */
export function useQuickEdits(onChanged: (ids: number[]) => void) {
  const { notify, fail } = useNotices();
  return useCallback(
    (what: string, ids: number[]): Promise<void> => {
      if (!ids.length) {
        notify(what === "Rotate" ? "Select a photo first, then press R to turn it." : `Select a photo first, then choose ${what}.`, "info");
        return Promise.resolve();
      }
      if (what !== "Quick Fix" && what !== "Rotate") {
        runMenu("review.edit");
        return Promise.resolve();
      }
      // one at a time: each Undo step remembers the photo as its own change left it (edit/editUndo.ts)
      return inTurn(async () => {
        try {
          if (what === "Rotate") {
            const r = await call("edits/update_orientation", { photo_ids: ids, quarter_turns: 1 });
            const failed = new Set(r.failed.map((f) => Number(f.id)));
            const first = ids.find((id) => !failed.has(id));
            onChanged(ids);
            if (!r.changed || first === undefined) return notify(`Nothing was turned: ${reasonsWords(r.failed)}`, "warn");
            const back = await undoOfLastEdit(first);
            notify(
              `Turned ${r.changed === 1 && ids.length === 1 ? "the photo" : `${r.changed} photo${r.changed === 1 ? "" : "s"}`} a quarter to the right${r.failed.length ? `; ${r.failed.length} could not be: ${reasonsWords(r.failed)}` : ""}`,
              r.failed.length ? "warn" : "done",
              { label: "Undo", run: () => back().then(() => onChanged(ids)) },
            );
            return;
          }
          // Quick Fix is on a photo once: the engine leaves a photo that has it already as it is. Undo is asked of a
          // photo it did change: on one left alone it would take back that photo's own last change.
          const probe = await withoutQuickFix(ids);
          const r = await call("edits/add_edit", { photo_ids: ids, edit: { kind: "quick_fix", params: {} } });
          onChanged(ids);
          const had = ids.length - r.failed.length - r.changed;
          const words = [
            r.changed ? `Quick Fix on ${r.changed} photo${r.changed === 1 ? "" : "s"}` : "",
            had ? `${had === 1 && ids.length === 1 ? "this photo" : had} already had Quick Fix` : "",
            r.failed.length ? `${r.failed.length} could not be fixed` : "",
          ].filter(Boolean);
          const said = words.join("; ").replace(/^./, (c) => c.toUpperCase());
          if (!r.changed || probe === null) return notify(said, "info");
          const back = await undoOfLastEdit(probe);
          notify(said, "done", { label: "Undo", run: () => back().then(() => onChanged(ids)) });
        } catch (e) {
          fail(e, what);
        }
      });
    },
    [notify, fail, onChanged],
  );
}

/** The first of these photos that has no Quick Fix yet (never a video), or null. */
async function withoutQuickFix(ids: number[]): Promise<number | null> {
  const photos = ids.filter((id) => photoStore.get(id)?.media_kind !== "video");
  const plain = photos.find((id) => photoStore.get(id)?.is_edited === false);
  if (plain !== undefined) return plain;
  for (const id of photos) {
    const list = await call("edits/get_edits", { photo_id: id }).catch(() => null);
    if (list && !list.edits.some((e) => e.kind === "quick_fix")) return id;
  }
  return null;
}

/** The selection's dates and place in one line each: "16 June 2019" and "Montepulciano"; one date for all. */
function ManyDates({ ids, onChanged }: { ids: number[]; onChanged: (ids: number[]) => void }) {
  const [place, setPlace] = useState<string | null>(null);
  const [dating, setDating] = useState(false);
  const key = ids.join(",");
  useEffect(() => {
    let live = true;
    setPlace(null);
    Promise.all(ids.slice(0, 30).map((photo_id) => call("filters/get_photo", { photo_id }).catch(() => null))).then((ds) => {
      if (!live) return;
      const cities = new Set(ds.map((d) => d?.place?.city ?? null));
      setPlace(cities.size === 1 ? [...cities][0] : cities.size > 1 ? "Several places" : null);
    });
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  const days = [...new Set(ids.map((id) => photoStore.get(id)?.taken?.value.slice(0, 10) ?? ""))].sort();
  const dated = days.filter(Boolean);
  // The engine's one definition of a date to check (waitingLevel), the same the sidebar and Needs review count.
  const toCheck = ids.filter((id) => {
    const p = photoStore.get(id);
    return !!p && !!waitingLevel(p);
  }).length;
  const withDate = ids.filter((id) => !!photoStore.get(id)?.taken).length;
  const words =
    days.length === 1 ? (days[0] ? plainDate(days[0]) : "No date") : dated.length ? `${plainDate(dated[0])} to ${plainDate(dated[dated.length - 1])}` : "No date";
  return (
    <Section id="d2.dates" title="Date" open={toCheck > 0} summary={words}>
      <div className="big">{words}</div>
      {place && <div className="muted">{place}</div>}
      {toCheck === 0 ? (
        <div className="dates-check ok">
          <Check size={14} aria-hidden="true" /> No dates to check
        </div>
      ) : (
        <div className="dates-check">
          {toCheck} date{toCheck === 1 ? "" : "s"} to check
        </div>
      )}
      <div className="row-gap">
        <button className="btn" onClick={() => setDating(true)} title="Give all the chosen photos one date (D)">
          One date for all {ids.length}… <span className="kbd">D</span>
        </button>
      </div>
      {withDate > 0 && <div className="muted small">{withDate === ids.length ? `All ${ids.length} have a date; it is replaced.` : `${withDate} of ${ids.length} already have a date; it is replaced.`}</div>}
      {dating && <CorrectDatesDialog ids={ids} onClose={() => setDating(false)} onChanged={onChanged} />}
    </Section>
  );
}

/** Tags for several photos: the tags every one of them has, and one box that adds a tag to all. */
function ManyTags({ ids, onChanged }: { ids: number[]; onChanged: (ids: number[]) => void }) {
  const { notify, fail } = useNotices();
  const [text, setText] = useState("");
  const add = async () => {
    const path = tagPathOf(text);
    if (!path) return notify("Type a tag first, such as Family or Trips > Italy, then press Enter.", "info");
    try {
      const r = await call("ratings/add_tags", { photo_ids: ids, tag_paths: [path] });
      setText("");
      if (!r.changed) return notify(`All ${ids.length} photos have the tag ${tagShown(path)} already.`, "info");
      const had = ids.length - r.changed - r.failed.length;
      notify(`Added the tag ${tagShown(path)} to ${r.changed} photo${r.changed === 1 ? "" : "s"}.${had > 0 ? ` ${had} had it already.` : ""}`, "done", {
        label: "Undo",
        run: () => call("ratings/undo_last_apply", { photo_ids: ids }).then(() => onChanged(ids)),
      });
      onChanged(ids);
    } catch (e) {
      fail(e, "Tag");
    }
  };
  return (
    <Section id="d2.tags-many" title="Tags" defaultOpen={false} summary={`for all ${ids.length}`}>
      <input
        className="input tag-input wide"
        aria-label={`Add a tag to all ${ids.length}`}
        placeholder={`+ Tag for all ${ids.length}`}
        title="Type a tag and press Enter: every chosen photo gets it (their other tags stay). Use › or > for a tag inside another."
        value={text}
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          e.stopPropagation();
          if (e.key === "Enter") void add();
        }}
      />
      <div className="muted small">Tags are added; the tags each photo has stay. T opens Tag… for more.</div>
    </Section>
  );
}

/** The marks bar under the picture (CC-073): stars, colour, Favourite and red X, for one photo or all chosen. */
function MarksBar({ ids, marks }: { ids: number[]; marks: Marks }) {
  const n = ids.length;
  const rating = sameOf(ids, (p) => p.rating) ?? 0;
  const colour = sameOf(ids, (p) => p.colour_label);
  const fav = sameOf(ids, (p) => p.favourite) ?? false;
  const red = sameOf(ids, (p) => p.red_x) ?? false;
  return (
    <div className="marks-bar" role="group" aria-label={n > 1 ? `Marks for all ${n}` : "Marks"}>
      <Stars value={rating} onSet={(v) => void marks.setRating(ids, v)} label={n > 1 ? "Stars for the selection" : "Stars"} />
      <Colours value={colour} onSet={(c) => void marks.setColour(ids, c)} />
      <span className="spacer" />
      <button className={`icon-btn mark-btn${fav ? " on" : ""}`} aria-pressed={fav} aria-label="Favourite" title="Favourite (F)" onClick={() => void marks.toggleFavourite(ids)}>
        <Heart size={18} className={`heart-icon${fav ? " on" : ""}`} fill={fav ? "currentColor" : "none"} aria-hidden="true" />
      </button>
      <button className={`icon-btn mark-btn red${red ? " on" : ""}`} aria-pressed={red} aria-label="Red X" title="Red X: delete it later (X)" onClick={() => void marks.toggleRedX(ids)}>
        <X size={18} aria-hidden="true" />
      </button>
    </div>
  );
}

/** "All file information…" at the very bottom of the panel (I). */
function FileInfoLink({ onOpen }: { onOpen: () => void }) {
  return (
    <div className="file-info-foot">
      <button className="link" onClick={onOpen} title="Everything written in the photo's file: camera, dates, title, place and more (I)">
        <Info size={14} aria-hidden="true" /> All file information… <span className="kbd">I</span>
      </button>
    </div>
  );
}

/** The value every one of these photos shares, or undefined when they differ. */
function sameOf<T>(ids: number[], get: (p: PhotoSummary) => T): T | undefined {
  const values = new Set(ids.map((id) => { const p = photoStore.get(id); return p ? get(p) : undefined; }));
  return values.size === 1 ? [...values][0] : undefined;
}

/** The photo's date as the date picker's starting value: as exact as the date is, a time kept to its day. */
function startDate(t: TakenDate | null | undefined): { value: string; precision: DatePrecision } {
  if (!t) return { value: "", precision: "day" };
  if (t.precision === "year") return { value: t.value.slice(0, 4), precision: "year" };
  if (t.precision === "month") return { value: t.value.slice(0, 7), precision: "month" };
  return { value: t.value.slice(0, 10), precision: "day" };
}

export function DetailsPanel({ ids, focus, marks, onOpenLarge, onNextIssue, onChanged, issueNav, inLarge = false, datesAsk, titleAsk }: Props) {
  usePhotoStoreVersion();
  const { notify, fail } = useNotices();
  const saveUnknown = useDateUnknown((ids) => changed(ids));
  const single = ids.length <= 1 ? (ids[0] ?? focus) : null;
  const [detail, setDetail] = useState<PhotoDetail | null>(null);
  const [albums, setAlbums] = useState<PhotoAlbum[]>([]);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [refresh, setRefresh] = useState(0);
  const tagsOn = useTagsOn();
  const [tagText, setTagText] = useState("");
  const [correcting, setCorrecting] = useState(false);
  const [dateText, setDateText] = useState("");
  const [datePrecision, setDatePrecision] = useState<DatePrecision>("day");
  const [dateUnknown, setDateUnknown] = useState<DateUnknown | null>(null);
  const [zoomed, setZoomed] = useState(false);
  /** Passed to the Issues box: its date question opens on Another date. */
  const [otherToken, setOtherToken] = useState(0);
  const [infoOpen, setInfoOpen] = useState(false);
  // A stack decided, undone or changed elsewhere: the photo's issues (and its Compare N) are asked again.
  const stacks = useSyncExternalStore(stackStore.subscribe, stackStore.getVersion);

  useEffect(() => {
    setCorrecting(false);
    setZoomed(false);
    setOtherToken(0);
    if (single === null) {
      setDetail(null);
      return;
    }
    let live = true;
    setLoadError(null);
    call("filters/get_photo", { photo_id: single })
      .then((d) => {
        if (!live) return;
        setDetail(d);
        photoStore.put([d.summary]);
      })
      .catch((e) => live && setLoadError(e?.plain ?? String(e)));
    call("albums/list_photo_albums", { photo_id: single })
      .then((a) => live && setAlbums(a))
      .catch(() => live && setAlbums([]));
    return () => {
      live = false;
    };
  }, [single, refresh, stacks]);

  // The library changed (a job ended, an approval): the photo shown is read again in place, so what is being
  // typed or chosen here stays.
  const version = useLibraryVersion("photos", "albums");
  useEffect(() => {
    if (!version || single === null) return;
    let live = true;
    Promise.all([call("filters/get_photo", { photo_id: single }), call("albums/list_photo_albums", { photo_id: single })])
      .then(([d, a]) => {
        if (!live) return;
        setDetail(d);
        photoStore.put([d.summary]);
        setAlbums(a);
      })
      .catch(() => undefined); // the photo is gone: the grid takes it out of the selection
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [version]);

  // D asked for the date choice: it waits for the photo's details, then opens. After the photo's own reset
  // above, so a date choice asked for on opening stays open.
  const askDates = datesAsk?.token ?? 0;
  const detailId = detail?.summary.photo_id ?? null;
  useEffect(() => {
    if (!askDates || single === null || detailId !== single || !detail) return;
    datesAsk?.taken();
    const worst = sortIssues(detail.issues)[0];
    if (worst && DATE_ISSUES.has(worst)) {
      setOtherToken((t) => t + 1); // the same choice as clicking Another date in the Issues box
      return;
    }
    const start = startDate(photoStore.get(single)?.taken ?? detail.summary.taken);
    setDateText(start.value);
    setDatePrecision(start.precision);
    setCorrecting(true);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [askDates, detailId, single]);

  const changed = useCallback(
    (changedIds: number[]) => {
      setRefresh((r) => r + 1);
      onChanged(changedIds);
    },
    [onChanged],
  );

  if (single === null && ids.length === 0) {
    return (
      <aside className="details" aria-label="Details">
        <section className="details-none" aria-label="No photo chosen">
          <MousePointerClick size={22} aria-hidden="true" />
          <strong>No photo chosen</strong>
          <p className="muted">Click a photo to see its date, marks, place, tags and albums here, and to fix them.</p>
          <p className="muted small">Ctrl+click adds a photo, Shift+click a run of photos. Space opens the large view.</p>
        </section>
      </aside>
    );
  }

  if (ids.length > 1) {
    const first = photoStore.get(ids[ids.length - 1]);
    return (
      <aside className="details" aria-label="Details">
        {first && (
          <div className="preview">
            <img src={photoImage(first, "large")} alt="" />
            <span className="preview-count">{ids.length} photos</span>
            <button className="preview-btn second" aria-label="Open large" title="Open large (Space)" onClick={() => onOpenLarge(first.photo_id)}>
              <Maximize2 size={14} aria-hidden="true" />
            </button>
            <button className="preview-btn" aria-label="Open in its own window" title="Open in its own window" onClick={() => void openOwnWindow(first.photo_id, notify)}>
              <ExternalLink size={14} aria-hidden="true" />
            </button>
          </div>
        )}
        <MarksBar ids={ids} marks={marks} />
        <TitleFields ids={ids} onChanged={onChanged} focusToken={titleAsk?.token} onFocused={titleAsk?.taken} />
        <ManyDates ids={ids} onChanged={changed} />
        <IssuesSummary ids={ids} onChanged={changed} refresh={refresh} />
        {tagsOn && <ManyTags ids={ids} onChanged={changed} />}
        <FileInfoLink onOpen={() => setInfoOpen(true)} />
        {infoOpen && <FileInfoWindow ids={ids} onClose={() => setInfoOpen(false)} />}
      </aside>
    );
  }

  const summary = single !== null ? photoStore.get(single) ?? detail?.summary : undefined;
  if (!summary || !detail || detail.summary.photo_id !== single) {
    return (
      <aside className="details" aria-label="Details">
        <div className="details-empty muted">{loadError ? `The details could not be loaded: ${loadError}` : "Loading details…"}</div>
      </aside>
    );
  }

  const dateIssue = detail.issues.length > 0;
  const tags = detail.tags;
  const place = detail.place;
  const placeText = placeWords(place);

  const saveDate = async () => {
    if (dateUnknown) {
      if (await saveUnknown([summary.photo_id], dateUnknown)) {
        setCorrecting(false);
        setDateUnknown(null);
      }
      return;
    }
    const answer = parseAnswer(dateText);
    if (!answer) {
      notify("Choose the day, the month or the year first, or type it, such as 2019-06-16, 2019-06 or 2019.", "info");
      return;
    }
    try {
      await call("review/set_taken_date", { photo_ids: [summary.photo_id], date: answer });
      setCorrecting(false);
      notify("Date corrected", "done", {
        label: "Undo",
        run: () => call("review/undo_last_decision", { photo_ids: [summary.photo_id] }).then(() => changed([summary.photo_id])),
      });
      changed([summary.photo_id]);
    } catch (e) {
      fail(e, "Correct date");
    }
  };

  const addTag = async () => {
    const path = tagPathOf(tagText);
    if (!path) {
      notify("Type a tag first, such as Family or Trips > Italy, then press Enter.", "info");
      return;
    }
    const id = summary.photo_id;
    try {
      const r = await call("ratings/add_tags", { photo_ids: [id], tag_paths: [path] });
      setTagText("");
      setRefresh((n) => n + 1);
      if (!r.changed) return notify(`The photo has the tag ${tagShown(path)} already.`, "info");
      notify(`Added the tag ${tagShown(path)}.`, "done", {
        label: "Undo",
        run: () => call("ratings/undo_last_apply", { photo_ids: [id] }).then(() => { setRefresh((n) => n + 1); changed([id]); }),
      });
      changed([id]);
    } catch (e) {
      fail(e, "Tag");
    }
  };

  const removeTag = async (path: string) => {
    try {
      await call("ratings/remove_tags", { photo_ids: [summary.photo_id], tag_paths: [path] });
      notify(`Tag ${path.split("|").join(" › ")} removed`, "done", {
        label: "Undo",
        run: () => call("ratings/undo_last_apply", { photo_ids: [summary.photo_id] }).then(() => setRefresh((r) => r + 1)),
      });
      setRefresh((r) => r + 1);
    } catch (e) {
      fail(e, "Remove tag");
    }
  };

  const ids1 = [summary.photo_id];
  // Accept and Correct are asked only while the date waits for a decision (the engine's one definition,
  // CC-068), or for a spot-check pick; a settled date shows as settled and can still be changed.
  const waiting = waitingLevel(summary);
  const asks = waiting !== null || (summary.stage === "archived" && summary.review_status === "Pending");
  const dateQuestion = detail.issues.some((i) => DATE_ISSUES.has(i));
  // CC-073: the Date section is open only while the date still needs checking (or is being changed)
  const dateOpen = asks || dateQuestion || correcting;
  const startCorrecting = () => {
    const start = startDate(summary.taken);
    setDateText(start.value);
    setDatePrecision(start.precision);
    setCorrecting(true);
  };
  const dateSummary = (
    <span className="date-summary">
      {photoDateWords(summary)}
      {!dateOpen && summary.taken ? <Check size={13} className="ok-mark" aria-label="settled" /> : null}
      {dateOpen && <DatesSummary level={waitingLevel(summary)} score={detail.date_score} />}
    </span>
  );
  const infoSummary = [detail.width && detail.height ? `${detail.width} × ${detail.height}` : null, detail.camera].filter(Boolean).join(", ") || undefined;
  return (
    <aside className="details" aria-label="Details">
      {!inLarge && (
        <div className={`preview${zoomed ? " zoomed" : ""}`}>
          <img src={photoImage(summary, zoomed ? "full" : "large")} alt={summary.file_name} />
          {summary.red_x && !zoomed && <RedX />}
          <button className="preview-btn second" aria-label="Open large" title="Open large (Space)" onClick={() => onOpenLarge(summary.photo_id)}>
            <Maximize2 size={14} aria-hidden="true" />
          </button>
          <button className="preview-btn" aria-label="Open in its own window" title="Open in its own window" onClick={() => void openOwnWindow(summary.photo_id, notify)}>
            <ExternalLink size={14} aria-hidden="true" />
          </button>
          <button className="preview-fit" aria-pressed={zoomed} title={zoomed ? "Fit the photo" : "Zoom in"} onClick={() => setZoomed((z) => !z)}>
            {zoomed ? "100%" : "Fit"} {zoomed ? <ZoomOut size={13} aria-hidden="true" /> : <ZoomIn size={13} aria-hidden="true" />}
          </button>
        </div>
      )}
      {!inLarge && <MarksBar ids={ids1} marks={marks} />}
      <TitleFields ids={ids1} onChanged={changed} focusToken={titleAsk?.token} onFocused={titleAsk?.taken} />
      {detail.damage && (
        // CC-103: the import's words on the photo itself, also after Keep (the file is still damaged)
        <div className="damaged-line" role="note" aria-label="Damaged file">
          <FileWarning size={15} aria-hidden="true" />
          <span>
            <strong>Damaged file</strong> {detail.damage}
          </span>
        </div>
      )}
      <Section id="d2.dates" title="Date" open={dateOpen} summary={dateSummary}>
        <div className="big">{summary.date_unknown ? UNKNOWN_WORDS[summary.date_unknown] : takenWords(summary.taken)}</div>
        <div className="muted">
          {summary.date_unknown ? "You said so on purpose: it is never asked about again" : summary.taken ? cameFromWords(summary.taken) : "Nothing says when it was taken"}
          {waiting ? ` · ${LEVEL_NAMES[waiting]}` : ""}
        </div>
        {detail.dates_found.length > 0 && (
          <ul className="dates-found">
            {detail.dates_found.map((d, i) => (
              <li key={i} className={d.is_conflict ? "conflict" : ""}>
                <span>{dateSourceWords(d.label)}</span>
                <span className="muted">{foundDateWords(d)}</span>
              </li>
            ))}
          </ul>
        )}
        {correcting ? (
          <div className="date-correct">
            <DatePicker
              autoFocus
              label="Correct date"
              precision={datePrecision}
              value={dateText}
              near={summary.taken?.value}
              onChange={(v, p) => {
                setDateText(v);
                setDatePrecision(p);
              }}
              onSubmit={() => void saveDate()}
              onCancel={() => setCorrecting(false)}
              unknown={dateUnknown}
              onUnknown={setDateUnknown}
            />
            <button className="btn primary" onClick={saveDate}>
              {dateUnknown ? "Date unknown" : "Use this date"}
            </button>
          </div>
        ) : asks ? (
          <div className="row-gap">
            <button
              className="btn"
              onClick={async () => {
                try {
                  const r = await call("review/set_taken_date", { photo_ids: ids1, use_suggestion: true });
                  if (r.failed.length) {
                    notify(`The date could not be accepted: ${r.failed[0].reason}. Use Correct date to give it.`, "warn");
                    return;
                  }
                  notify("Date accepted", "done", {
                    label: "Undo",
                    run: () => call("review/undo_last_decision", { photo_ids: ids1 }).then(() => changed(ids1)),
                  });
                  changed(ids1);
                } catch (e) {
                  fail(e, "Accept date");
                }
              }}
            >
              Accept date
            </button>
            <button className="btn" onClick={startCorrecting}>
              Correct date <span className="kbd">D</span>
            </button>
          </div>
        ) : (
          <div className="row-gap">
            <span className="dates-check ok">
              <Check size={14} aria-hidden="true" /> Date settled: nothing to check
            </span>
            <button className="link" onClick={startCorrecting}>
              Change the date
            </button>
          </div>
        )}
      </Section>
      {dateIssue && <IssuesBox detail={detail} onChanged={changed} onNext={onNextIssue} nav={issueNav} otherToken={otherToken} />}
      {!detail.issues.includes("similar_stack") && <SimilarAgain photoId={summary.photo_id} />}
      <IPhoneEditsLine photoId={ids1[0]} detail={detail} />
      <Section id="d2.location" title="Location" defaultOpen={false} summary={placeText ?? "No location"}>
        <div className="row-split">
          <span>
            {placeText ?? <span className="muted">No location</span>}
            {place && <span className="muted small"> · {placeLabel(place.method)}</span>}
          </span>
          <button className="link" onClick={() => runMenu("view.map")}>
            Show on map
          </button>
        </div>
      </Section>
      {tagsOn && (
        <Section id="d2.tags" title="Tags" defaultOpen={false} summary={tags.length ? tags.map((t) => t.split("|").pop()).join(", ") : "None"}>
          <div className="chips">
            {tags.map((t) => (
              <span key={t} className="chip" title={t.split("|").join(" › ")}>
                {t.split("|").join(" › ")}
                <button className="chip-x" aria-label={`Remove tag ${t.split("|").join(" › ")}`} onClick={() => void removeTag(t)}>
                  ×
                </button>
              </span>
            ))}
            <input
              className="input tag-input"
              aria-label="Add a tag"
              placeholder="+ Tag"
              title="Type a tag and press Enter; use › or > for a tag inside another (Trips › Italy)"
              value={tagText}
              onChange={(e) => setTagText(e.target.value)}
              onKeyDown={(e) => {
                e.stopPropagation();
                if (e.key === "Enter") void addTag();
              }}
            />
          </div>
        </Section>
      )}
      <Section id="d2.albums" title="Albums" defaultOpen={false} summary={albums.length ? albums.map((a) => a.path[a.path.length - 1]).join(", ") : detail.albums.length ? String(detail.albums.length) : "None"}>
        <div className="row-split">
          <span>
            {albums.length ? albums.map((a) => a.path.join(" › ")).join(", ") : detail.albums.length ? (detail.albums.length === 1 ? "In 1 album" : `In ${detail.albums.length.toLocaleString()} albums`) : <span className="muted">In no album</span>}
          </span>
          <button className="link" onClick={() => runMenu("albums.add")}>
            <Plus size={12} aria-hidden="true" /> Add to album
          </button>
        </div>
      </Section>
      <Section id="d2.copies" title="Copies" defaultOpen={false} summary={String(detail.copies.length || 1)}>
        {detail.copies.length ? (
          <ul className="plain-list">
            {detail.copies.map((c, i) => (
              <li key={i}>
                {c.original_folder}/{c.original_filename} {c.kept ? <span className="tag-suggested">kept</span> : null}
              </li>
            ))}
          </ul>
        ) : (
          <div className="muted">Only this copy.</div>
        )}
        {detail.also_found_in.length > 0 && <div className="muted">Also found in: {detail.also_found_in.join(", ")}</div>}
      </Section>
      <Section id="d2.info" title="Information" defaultOpen={false} summary={infoSummary}>
        <dl className="facts">
          <dt>File</dt>
          <dd>{summary.file_name}</dd>
          {detail.width && detail.height && (
            <>
              <dt>Size</dt>
              <dd>
                {detail.width} × {detail.height}
              </dd>
            </>
          )}
          {detail.camera && (
            <>
              <dt>Camera</dt>
              <dd>{detail.camera}</dd>
            </>
          )}
          {detail.lens && (
            <>
              <dt>Lens</dt>
              <dd>{detail.lens}</dd>
            </>
          )}
          {detail.damage && (
            <>
              <dt>Damaged file</dt>
              <dd>{detail.damage}</dd>
            </>
          )}
          {detail.original_folder && (
            <>
              <dt>Original folder</dt>
              <dd>{detail.original_folder}</dd>
            </>
          )}
          {detail.session_id && (
            <>
              <dt>Import</dt>
              <dd>{detail.session_id}</dd>
            </>
          )}
        </dl>
        <PhotoFileLinks photoId={summary.photo_id} />
      </Section>
      <FileInfoLink onOpen={() => setInfoOpen(true)} />
      {infoOpen && <FileInfoWindow ids={ids1} onClose={() => setInfoOpen(false)} />}
    </aside>
  );
}

function placeLabel(method: string): string {
  return method === "operator" ? "Placed by hand" : method === "camera" ? "From the camera" : "Estimated";
}

/** The Dates heading: the numbered level and its name while the date waits for review, else how sure the app is. */
function DatesSummary({ level, score }: { level: number | null; score: number | null }) {
  if (level) {
    return (
      <span className="level-summary">
        <span className={`level-chip level-${level}`}>{level}</span> {LEVEL_NAMES[level]}
      </span>
    );
  }
  return score != null ? <>{sureWords(score)}</> : null;
}

/** The words for a photo's iPhone edits (CC-058): "From iPhone: crop, straighten" and "Edited on iPhone: Vivid". */
/** One date found, in words: an ignored date (a 1 January placeholder, an impossible date) says why
 * instead of its value, so it never reads as the photo's date (CC-063). */
export function foundDateWords(d: DateFound): string {
  if (d.role === "ignored" && d.note) return d.note;
  return takenWords({ value: d.value, precision: d.precision, source: d.family });
}

export function iphoneLines(list: EditList | null): string[] {
  if (!list?.iphone) return [];
  const lines: string[] = [];
  const made = list.edits.filter((e) => e.from_iphone).map((e) => e.kind.replace(/_/g, " "));
  const turned = list.iphone.how !== "none" && made.length === 0 && list.quarter_turns !== 0;
  if (made.length) lines.push(`From iPhone: ${made.join(", ")}`);
  else if (turned) lines.push("From iPhone: turned");
  if (list.iphone.notes.length) lines.push(`Edited on iPhone: ${list.iphone.notes.join(", ")}`);
  return lines;
}

/** One photo's iPhone edits under its quick edits: what became this app's edits, and the looks only noted. */
function IPhoneEditsLine({ photoId, detail }: { photoId: number | undefined; detail: PhotoDetail }) {
  const [list, setList] = useState<EditList | null>(null);
  useEffect(() => {
    let live = true;
    setList(null);
    if (photoId === undefined) return;
    call("edits/get_edits", { photo_id: photoId })
      .then((l) => live && setList(l))
      .catch(() => live && setList(null));
    return () => {
      live = false;
    };
  }, [photoId, detail]);
  const lines = iphoneLines(list);
  if (!lines.length) return null;
  return (
    <div className="iphone-edits muted small" title="Edits made on the iPhone. The original file is never changed.">
      {lines.map((l) => (
        <div key={l}>{l}</div>
      ))}
    </div>
  );
}

