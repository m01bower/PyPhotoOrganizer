/**
 * Build a filter album's filter right in the album editor (boards AlbumNew and AlbumTree): the
 * same rule builder as the Filter window (components/FilterBuilder), starting empty or from a
 * saved filter, with the sentence and a live count. A filter album points to one saved filter
 * (albums contract), so "Use for <album>" saves the rules as a saved filter named after the album
 * and chooses it; when the album already has its own filter (named after it, used by no other
 * album, not a system filter) that filter is changed instead of making another. Where the filter
 * looks is chosen in the editor afterwards, with a count on every choice.
 */
import { useEffect, useState } from "react";
import { call } from "../api/client";
import { makeFilter } from "../api/filters";
import type { Filter, SavedFilter, SavedFilterInfo } from "../api/types";
import { FilterBuilder, useFilterPreview } from "../components/FilterBuilder";
import { useNotices } from "../state/notices";
import { loadSavedFilters } from "./parts";

/** The album's own filter: changed in place rather than copied. */
function isOwn(f: SavedFilter | null, albumName: string): f is SavedFilter {
  return !!f && !f.is_system && f.used_in_count <= 1 && f.name === albumName;
}

/** A name for the album's new filter: the album's own, or the first free one like it (case ignored). */
function freeFilterName(albumName: string, taken: Set<string>): string {
  const names = [albumName, `${albumName} (album)`, ...Array.from({ length: 20 }, (_, i) => `${albumName} (album ${i + 2})`)];
  return names.find((n) => !taken.has(n.toLowerCase())) ?? albumName;
}

export function AlbumFilterBuilder({ albumName, filterId, initial = null, onUse, onClose }: {
  albumName: string;
  /** The album's saved filter now, the starting point; null starts empty (or from initial). */
  filterId: number | null;
  /** Photo Review's filter, to start from instead of nothing. */
  initial?: Filter | null;
  /** The saved filter to use; changedInPlace when the album's own filter was saved over, made
   *  when a new saved filter was made for it. */
  onUse: (filterId: number, changedInPlace: boolean, made: { id: number; name: string } | null) => void;
  onClose: () => void;
}) {
  const { notify, fail } = useNotices();
  const [list, setList] = useState<SavedFilterInfo[] | null>(null);
  const [from, setFrom] = useState<number | null>(filterId);
  const [start, setStart] = useState<SavedFilter | null>(null);
  const [draft, setDraft] = useState<Filter>(initial ?? makeFilter());
  const [name, setName] = useState<string | null>(null);
  const [find, setFind] = useState("");
  const [saving, setSaving] = useState(false);
  const preview = useFilterPreview(draft, null);
  const inPlace = isOwn(start, albumName) && start.filter_id === filterId;
  const shownName = name ?? (inPlace && start ? start.name : freeFilterName(albumName, new Set((list ?? []).map((f) => f.name.toLowerCase()))));

  useEffect(() => {
    let live = true;
    loadSavedFilters(true)
      .then((l) => live && setList(l))
      .catch(() => live && setList([]));
    return () => {
      live = false;
    };
  }, []);

  useEffect(() => {
    let live = true;
    if (from === null) {
      setStart(null);
      setDraft(initial ?? makeFilter());
      return;
    }
    call("filters/get_saved_filter", { filter_id: from })
      .then((f) => {
        if (!live) return;
        setStart(f);
        setDraft(f.filter);
      })
      .catch((e) => live && fail(e, "Saved filter"));
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [from, fail]);

  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !document.querySelector(".popover")) {
        e.stopPropagation();
        onClose();
      }
    };
    window.addEventListener("keydown", key, true);
    return () => window.removeEventListener("keydown", key, true);
  }, [onClose]);

  const use = async () => {
    if (!draft.root.items.length) {
      notify("Add at least one rule on the left first: a filter with no rules would hold every photo.", "warn");
      return;
    }
    setSaving(true);
    try {
      if (inPlace && start) {
        await call("filters/update_saved_filter", { filter_id: start.filter_id, filter: draft });
        notify(`Saved the filter "${start.name}" for ${albumName}.`, "done");
        onUse(start.filter_id, true, null);
        return;
      }
      const clean = shownName.trim();
      if (!clean) {
        notify("Give the new filter a name first: it is kept with your saved filters.", "warn");
        return;
      }
      const clash = (list ?? []).find((f) => f.name.toLowerCase() === clean.toLowerCase());
      if (clash) {
        notify(`A saved filter is already called “${clash.name}”. Choose another name for this one.`, "warn");
        return;
      }
      const f = await call("filters/create_saved_filter", { name: clean, filter: draft });
      notify(`Saved as the filter “${f.name}” and chosen for ${albumName}. Discard takes it back with the album's changes.`, "done");
      onUse(f.filter_id, false, { id: f.filter_id, name: f.name });
    } catch (e) {
      fail(e, "Save the album's filter");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="modal-back al-fb" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="modal filter-window" role="dialog" aria-label={`Filter for ${albumName}`} aria-modal="true">
        <div className="modal-head">
          <strong>Filter for {albumName}</strong>
          <label className="al-fb-from">
            <span>Start from</span>
            <select className="input" aria-label="Start from" value={from ?? ""} onChange={(e) => setFrom(e.target.value ? Number(e.target.value) : null)}>
              <option value="">{initial ? "The filter from Photo Review" : "Nothing: an empty filter"}</option>
              {(list ?? []).map((f) => (
                <option key={f.filter_id} value={f.filter_id}>
                  {f.name}
                  {f.is_system ? " (system)" : ""}
                </option>
              ))}
            </select>
          </label>
          <input className="input find" placeholder="Find a filter" aria-label="Find a filter" value={find} onChange={(e) => setFind(e.target.value)} onKeyDown={(e) => e.stopPropagation()} />
          <span className="spacer" />
          <button className="btn ghost" aria-label="Close" onClick={onClose}>
            ×
          </button>
        </div>
        <FilterBuilder value={draft} onChange={setDraft} find={find} />
        <div className="reads-as">
          <span className="muted">Reads as</span> <span>{preview.sentence}</span>
        </div>
        <div className="modal-foot">
          <strong aria-label="Photos matching">
            {preview.count === null ? "…" : preview.count.toLocaleString()} photo{preview.count === 1 ? "" : "s"} match in the whole archive
          </strong>
          <span className="muted small">Where it looks is chosen next, in the album.</span>
          <button className="link" onClick={() => setDraft(makeFilter())}>
            Clear all
          </button>
          <span className="spacer" />
          {inPlace ? (
            <span className="muted small">Saves over “{shownName}”, used by this album only</span>
          ) : (
            <label className="al-fb-name">
              <span>Saved as</span>
              <input className="input" aria-label="Saved as" value={shownName} onChange={(e) => setName(e.target.value)} onKeyDown={(e) => e.stopPropagation()} />
            </label>
          )}
          <button className="btn" onClick={onClose}>
            Cancel
          </button>
          <button className="btn primary" onClick={() => void use()}>
            {saving ? "Saving…" : `Use for ${albumName}`}
          </button>
        </div>
      </div>
    </div>
  );
}
