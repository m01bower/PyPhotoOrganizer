/**
 * The photos side of a hand-picked album (board AlbumHandPicked): "In the album" with the
 * suggestions strip on top (photos its suggestion filter finds that are not in the album yet, with
 * tick boxes and Tick all; nothing is added without you), and "Find photos to add" (words, a place,
 * a tag… or just the newest photos, each with a tick box). Ticked photos are added through the draft,
 * like every other change, so they wait for Write.
 */
import { Filter as FilterIcon, Search } from "lucide-react";
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { call } from "../api/client";
import { combineFilters, makeFilter } from "../api/filters";
import type { Filter, PhotoSummary } from "../api/types";
import { PhotoCell } from "../components/PhotoCell";
import { photoWords } from "./tree";

const STRIP = 40;
const FIND = 120;

/** Photos not in the album: the album's own members (when written) and those the draft adds. */
function notIn(albumId: number | null, f: Filter | null): Filter | null {
  if (albumId === null) return f;
  return combineFilters(f, makeFilter([{ type: "rule", kind: "in_album", album_ids: [albumId], include_sub_albums: false, negate: true }]));
}

export function TickGrid({ photos, ticked, onTick, label, strip = false }: {
  photos: PhotoSummary[];
  ticked: Set<number>;
  onTick: (id: number) => void;
  label: string;
  strip?: boolean;
}) {
  return (
    <div className={strip ? "al-strip" : "al-thumbs"} role="grid" aria-label={label}>
      {photos.map((p) => (
        <div key={p.photo_id} className="al-tick-cell">
          <PhotoCell photo={p} photoId={p.photo_id} size="small" selected={ticked.has(p.photo_id)} focused={false} onClick={(id) => onTick(id)} />
          <input type="checkbox" className="al-tick" aria-label={`Tick photo ${p.photo_id}`} checked={ticked.has(p.photo_id)} onChange={() => onTick(p.photo_id)} />
        </div>
      ))}
    </div>
  );
}

function useTicks(): [Set<number>, (id: number) => void, (ids: number[]) => void] {
  const [ticked, setTicked] = useState<Set<number>>(new Set());
  const tick = (id: number) =>
    setTicked((t) => {
      const n = new Set(t);
      if (n.has(id)) n.delete(id);
      else n.add(id);
      return n;
    });
  return [ticked, tick, (ids) => setTicked(new Set(ids))];
}

export function Suggestions({ albumId, filterId, filterName, added, onAdd }: {
  albumId: number | null;
  filterId: number;
  filterName: string;
  /** Photos the draft already adds: not suggested again. */
  added: number[];
  onAdd: (ids: number[]) => void;
}) {
  const [photos, setPhotos] = useState<PhotoSummary[] | null>(null);
  const [ticked, tick, setTicks] = useTicks();
  const addedKey = added.join(",");
  useEffect(() => {
    let live = true;
    setPhotos(null);
    setTicks([]);
    (async () => {
      const saved = await call("filters/get_saved_filter", { filter_id: filterId });
      const page = await call("filters/list_photos", { filter: notIn(albumId, saved.filter), page_size: STRIP + added.length });
      const skip = new Set(added);
      if (live) setPhotos(page.items.filter((p) => !skip.has(p.photo_id)).slice(0, STRIP));
    })().catch(() => live && setPhotos([]));
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [albumId, filterId, addedKey]);

  return (
    <div className="al-suggest" aria-label="Suggestions">
      <div className="al-row-gap">
        <FilterIcon size={13} aria-hidden="true" />
        <strong>
          {photos === null ? "Looking for suggestions…" : `${photos.length}${photos.length === STRIP ? "+" : ""} suggestion${photos.length === 1 ? "" : "s"} from “${filterName}”`}
        </strong>
        <span className="muted">Not in the album yet</span>
        <span className="spacer" />
        {ticked.size > 0 && (
          <button className="btn primary" onClick={() => onAdd([...ticked])}>
            Add {photoWords(ticked.size)}
          </button>
        )}
        <button className="link" onClick={() => setTicks(ticked.size === (photos?.length ?? 0) ? [] : (photos ?? []).map((p) => p.photo_id))}>
          {photos && ticked.size === photos.length && photos.length ? "Untick all" : "Tick all"}
        </button>
      </div>
      {photos && photos.length > 0 ? <TickGrid photos={photos} ticked={ticked} onTick={tick} label="Suggested photos" strip /> : photos && <p className="muted small">Every photo it finds is in the album already.</p>}
    </div>
  );
}

export function FindToAdd({ albumId, albumName, added, onAdd }: { albumId: number | null; albumName: string; added: number[]; onAdd: (ids: number[]) => void }) {
  const [text, setText] = useState("");
  const [photos, setPhotos] = useState<PhotoSummary[] | null>(null);
  const [ticked, tick, setTicks] = useTicks();
  const skip = useMemo(() => new Set(added), [added]);
  useEffect(() => {
    let live = true;
    const t = setTimeout(async () => {
      try {
        let base: Filter | null = null;
        if (text.trim()) base = (await call("filters/find_photos", { text: text.trim(), page_size: 1 })).filter;
        const page = await call("filters/list_photos", { filter: notIn(albumId, base), sort: [{ field: "date_added", descending: true }], page_size: FIND });
        if (live) setPhotos(page.items);
      } catch {
        if (live) setPhotos([]);
      }
    }, 200);
    return () => {
      live = false;
      clearTimeout(t);
    };
  }, [text, albumId]);
  const shown = (photos ?? []).filter((p) => !skip.has(p.photo_id));
  return (
    <div className="al-find">
      <div className="al-row-gap al-pad">
        <label className="al-search">
          <Search size={14} aria-hidden="true" />
          <input className="input" aria-label="Find photos" placeholder="Find photos: words, a place, a tag, a year…" value={text} onChange={(e) => setText(e.target.value)} />
        </label>
        <span className="spacer" />
        <button className="btn primary" onClick={() => {
            onAdd([...ticked]);
            setTicks([]);
          }}>
          {ticked.size ? `Add ${photoWords(ticked.size)} to ${albumName}` : "Tick photos to add"}
        </button>
      </div>
      {photos === null ? (
        <p className="muted al-pad">Looking…</p>
      ) : !shown.length ? (
        <p className="muted al-pad">{text.trim() ? "No photo outside the album matches." : "Every photo is in the album already."}</p>
      ) : (
        <TickGrid photos={shown} ticked={ticked} onTick={tick} label="Photos to add" />
      )}
    </div>
  );
}

/** "In the album" | "Find photos to add". */
export function ViewSwitch({ finding, onChange }: { finding: boolean; onChange: (finding: boolean) => void }): ReactNode {
  return (
    <div className="seg al-views" role="tablist" aria-label="Photos shown">
      <button role="tab" aria-selected={!finding} className={!finding ? "on" : ""} onClick={() => onChange(false)}>
        In the album
      </button>
      <button role="tab" aria-selected={finding} className={finding ? "on" : ""} onClick={() => onChange(true)}>
        Find photos to add
      </button>
    </div>
  );
}
