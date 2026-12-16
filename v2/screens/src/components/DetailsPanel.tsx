/**
 * The details panel on the right (Spec 7, Details panel): boxed, folding sections that follow the
 * selected photo. Issues (only with an issue), Preview, Dates, Marks, Quick edits, Location, Tags,
 * Albums, then Copies and File and camera folded with a summary in the heading.
 * Several photos selected: a short version; stars and colours wait for Apply (the selection bar),
 * Favourite and Red X happen at once.
 */
import { useCallback, useEffect, useState } from "react";
import { call, photoImage } from "../api/client";
import { COLOURS } from "../api/filters";
import type { ColourLabel, PhotoAlbum, PhotoDetail } from "../api/types";
import { useNotices } from "../state/notices";
import { photoStore, usePhotoStoreVersion } from "../state/photoStore";
import type { Marks } from "../state/useMarks";
import { IssuesBox, IssuesSummary, parseAnswer, takenWords } from "./IssuesBox";
import { COLOUR_HEX } from "./PhotoCell";
import { Section } from "./Section";

export interface Staged {
  rating?: number;
  colour?: ColourLabel | null;
}

interface Props {
  ids: number[];
  focus: number | null;
  marks: Marks;
  staged: Staged;
  onStage: (s: Staged) => void;
  onOpenLarge: (id: number) => void;
  onNextIssue: () => void;
  /** Photos whose details changed in the engine (a date fixed): reload them. */
  onChanged: (ids: number[]) => void;
  compact?: boolean;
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
          {n <= value ? "★" : "☆"}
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

function notBuilt(notify: (t: string) => void, what: string) {
  notify(`${what} is not built in the screens yet; it comes with the edit view.`);
}

export function DetailsPanel({ ids, focus, marks, staged, onStage, onOpenLarge, onNextIssue, onChanged }: Props) {
  usePhotoStoreVersion();
  const { notify, fail } = useNotices();
  const single = ids.length <= 1 ? (ids[0] ?? focus) : null;
  const [detail, setDetail] = useState<PhotoDetail | null>(null);
  const [albums, setAlbums] = useState<PhotoAlbum[]>([]);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [refresh, setRefresh] = useState(0);
  const [tagText, setTagText] = useState("");
  const [correcting, setCorrecting] = useState(false);
  const [dateText, setDateText] = useState("");

  useEffect(() => {
    setCorrecting(false);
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
  }, [single, refresh]);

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
        <div className="details-empty muted">Click a photo to see its details here.</div>
      </aside>
    );
  }

  if (ids.length > 1) {
    const first = photoStore.get(ids[ids.length - 1]);
    return (
      <aside className="details" aria-label="Details">
        <IssuesSummary ids={ids} onChanged={changed} />
        {first && (
          <div className="preview">
            <img src={photoImage(first, "large")} alt="" />
            <button className="preview-btn" aria-label="Open large" onClick={() => onOpenLarge(first.photo_id)}>
              ⤢
            </button>
          </div>
        )}
        <Section id="d.marks" title="Marks" summary={`${ids.length} photos`}>
          <Stars value={staged.rating ?? 0} onSet={(n) => onStage({ ...staged, rating: n })} label="Stars for the selection" />
          <Colours value={staged.colour} onSet={(c) => onStage({ ...staged, colour: c })} />
          <div className="row-gap">
            <button className="btn" onClick={() => void marks.toggleFavourite(ids)}>
              ♡ Favourite <span className="kbd">F</span>
            </button>
            <button className="btn" onClick={() => void marks.toggleRedX(ids)}>
              ✕ Red X <span className="kbd">D</span>
            </button>
          </div>
          <div className="muted small">Stars and colours wait for Apply in the bar below.</div>
        </Section>
        <QuickEdits count={ids.length} onClick={(w) => notBuilt(notify, w)} />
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
  const placeWords = place ? [place.city, place.region, place.country].filter(Boolean).join(", ") : "";

  const saveDate = async () => {
    const answer = parseAnswer(dateText);
    if (!answer) {
      notify("Type a year, a month or a day, such as 2019, 2019-06 or 2019-06-16.", "info");
      return;
    }
    try {
      await call("review/set_taken_date", { photo_ids: [summary.photo_id], date: answer });
      setCorrecting(false);
      notify("Date corrected", "done", {
        label: "Undo",
        run: () => void call("review/undo_last_decision", {}).then(() => changed([summary.photo_id])),
      });
      changed([summary.photo_id]);
    } catch (e) {
      fail(e, "Correct date");
    }
  };

  const addTag = async () => {
    const path = tagText.trim().replace(/\s*[>›]\s*/g, "|");
    if (!path) {
      notify("Type a tag first, such as Family or Trips > Italy.", "info");
      return;
    }
    try {
      await call("ratings/add_tags", { photo_ids: [summary.photo_id], tag_paths: [path] });
      setTagText("");
      setRefresh((r) => r + 1);
    } catch (e) {
      fail(e, "Tag");
    }
  };

  const removeTag = async (path: string) => {
    try {
      await call("ratings/remove_tags", { photo_ids: [summary.photo_id], tag_paths: [path] });
      notify(`Tag ${path.split("|").pop()} removed`, "done", {
        label: "Undo",
        run: () => void call("ratings/add_tags", { photo_ids: [summary.photo_id], tag_paths: [path] }).then(() => setRefresh((r) => r + 1)),
      });
      setRefresh((r) => r + 1);
    } catch (e) {
      fail(e, "Remove tag");
    }
  };

  const ids1 = [summary.photo_id];
  return (
    <aside className="details" aria-label="Details">
      {dateIssue && <IssuesBox detail={detail} onChanged={changed} onNext={onNextIssue} />}
      <div className="preview">
        <img src={photoImage(summary, "large")} alt={summary.file_name} />
        <button className="preview-btn" aria-label="Open large" title="Open large (Space)" onClick={() => onOpenLarge(summary.photo_id)}>
          ⤢
        </button>
        <a
          className="preview-btn second"
          aria-label="Open in its own window"
          title="Open in its own window"
          href={photoImage(summary, "full")}
          target="_blank"
          rel="noreferrer"
        >
          ↗
        </a>
      </div>
      <Section id="d.dates" title="Dates" open={!dateIssue} summary={detail.date_score != null ? `Score ${detail.date_score}` : undefined}>
        <div className="big">{takenWords(summary.taken)}</div>
        <div className="muted">
          {summary.taken ? `From the ${summary.taken.source}` : "Nothing says when it was taken"}
          {summary.date_level ? ` · review level ${summary.date_level}` : ""}
        </div>
        {detail.dates_found.length > 0 && (
          <ul className="dates-found">
            {detail.dates_found.map((d, i) => (
              <li key={i} className={d.is_conflict ? "conflict" : ""}>
                <span>{d.label}</span>
                <span className="muted">{takenWords({ value: d.value, precision: d.precision, source: d.family })}</span>
              </li>
            ))}
          </ul>
        )}
        {correcting ? (
          <div className="row-gap">
            <input
              className="input"
              autoFocus
              aria-label="Correct date"
              placeholder="2019-06-16, 2019-06 or 2019"
              value={dateText}
              onChange={(e) => setDateText(e.target.value)}
              onKeyDown={(e) => {
                e.stopPropagation();
                if (e.key === "Enter") void saveDate();
                if (e.key === "Escape") setCorrecting(false);
              }}
            />
            <button className="btn primary" onClick={saveDate}>
              Use this date
            </button>
          </div>
        ) : (
          <div className="row-gap">
            <button
              className="btn"
              onClick={async () => {
                try {
                  await call("review/set_taken_date", { photo_ids: ids1, use_suggestion: true });
                  notify("Date accepted", "done");
                  changed(ids1);
                } catch (e) {
                  fail(e, "Accept date");
                }
              }}
            >
              Accept date
            </button>
            <button className="btn" onClick={() => { setDateText(summary.taken?.value.slice(0, 10) ?? ""); setCorrecting(true); }}>
              Correct date
            </button>
          </div>
        )}
      </Section>
      <Section id="d.marks" title="Marks">
        <div className="marks-row">
          <Stars value={summary.rating} onSet={(n) => void marks.setRating(ids1, n)} />
          <Colours value={summary.colour_label} onSet={(c) => void marks.setColour(ids1, c)} />
        </div>
        <div className="row-gap">
          <button className={`btn${summary.favourite ? " on" : ""}`} aria-pressed={summary.favourite} onClick={() => void marks.toggleFavourite(ids1)}>
            {summary.favourite ? "♥" : "♡"} Favourite <span className="kbd">F</span>
          </button>
          <button className={`btn${summary.red_x ? " on danger" : ""}`} aria-pressed={summary.red_x} onClick={() => void marks.toggleRedX(ids1)}>
            ✕ Red X <span className="kbd">D</span>
          </button>
        </div>
      </Section>
      <QuickEdits count={1} onClick={(w) => notBuilt(notify, w)} />
      <Section id="d.location" title="Location" summary={place ? placeLabel(place.method) : undefined}>
        <div className="row-split">
          <span>{placeWords || <span className="muted">No location</span>}</span>
          <button className="link" onClick={() => notify("The map is not built in the screens yet.")}>
            Show on map
          </button>
        </div>
      </Section>
      <Section id="d.tags" title="Tags" summary={String(tags.length)}>
        <div className="chips">
          {tags.map((t) => (
            <span key={t} className="chip" title={t.split("|").join(" › ")}>
              {t.split("|").pop()}
              <button className="chip-x" aria-label={`Remove tag ${t}`} onClick={() => void removeTag(t)}>
                ×
              </button>
            </span>
          ))}
          <input
            className="input tag-input"
            aria-label="Add a tag"
            placeholder="+ Tag"
            value={tagText}
            onChange={(e) => setTagText(e.target.value)}
            onKeyDown={(e) => {
              e.stopPropagation();
              if (e.key === "Enter") void addTag();
            }}
          />
        </div>
      </Section>
      <Section id="d.albums" title="Albums" summary={String(albums.length || detail.albums.length)}>
        <div className="row-split">
          <span>
            {albums.length ? albums.map((a) => a.path.join(" › ")).join(", ") : detail.albums.length ? `${detail.albums.length} album(s)` : <span className="muted">In no album</span>}
          </span>
          <button className="link" onClick={() => notify("Add to album is not built in the screens yet.")}>
            + Add to album
          </button>
        </div>
      </Section>
      <Section id="d.copies" title="Copies" defaultOpen={false} summary={String(detail.copies.length || 1)}>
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
      <Section id="d.file" title="File and camera" defaultOpen={false} summary={detail.camera ?? undefined}>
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
      </Section>
    </aside>
  );
}

function placeLabel(method: string): string {
  return method === "operator" ? "Placed by hand" : method === "camera" ? "From the camera" : "Estimated";
}

function QuickEdits({ count, onClick }: { count: number; onClick: (what: string) => void }) {
  const items: [string, string, string?][] = [
    ["Quick Fix", "✦"],
    ["Red-eye", "◉"],
    ["Straighten", "⟋"],
    ["Rotate", "↻", "R"],
    ["Edit", "✎", "E"],
  ];
  return (
    <Section id="d.quick" title="Quick edits" summary={count > 1 ? `${count} photos` : undefined}>
      <div className="quick-edits">
        {items.map(([name, icon, key]) => (
          <button key={name} className="quick" onClick={() => onClick(name)}>
            <span aria-hidden="true">{icon}</span>
            <span>
              {name} {key && <span className="kbd">{key}</span>}
            </span>
          </button>
        ))}
      </div>
    </Section>
  );
}
