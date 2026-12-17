/**
 * Pieces the album screens share: "Where its filter looks" with a photo count on every choice
 * (there is no default), "Put it in" (where in the tree) and the saved filter picker.
 */
import { ChevronDown, Filter as FilterIcon, Plus } from "lucide-react";
import { useEffect, useState } from "react";
import { call } from "../api/client";
import type { Filter, SavedFilterInfo, Scope } from "../api/types";
import { scopeCounts, scopeOptions } from "./tree";

export function ScopeChoice({ filter, parent, top, value, onChange, name = "scope" }: {
  /** The filter whose photos are counted; null while no filter is chosen. */
  filter: Filter | null;
  /** The parent album, or null at the top level; id null when it is not written yet. */
  parent: { id: number | null; name: string } | null;
  top: { id: number | null; name: string } | null;
  value: Scope | null;
  onChange: (s: Scope) => void;
  name?: string;
}) {
  const [counts, setCounts] = useState<Partial<Record<Scope, number>> | null>(null);
  const parentId = parent?.id ?? null;
  const topId = top?.id ?? null;
  useEffect(() => {
    let live = true;
    setCounts(null);
    if (!filter) return;
    scopeCounts(filter, parentId, topId)
      .then((c) => live && setCounts(c))
      .catch(() => live && setCounts({}));
    return () => {
      live = false;
    };
  }, [filter, parentId, topId]);

  const options = scopeOptions(parent?.name ?? null, top?.name ?? null);
  return (
    <div className="al-section">
      <div className="al-head">
        <strong>Where its filter looks</strong>
        {!value && <span className="al-amber">Choose one</span>}
      </div>
      <div role="radiogroup" aria-label="Where its filter looks">
        {options.map((o) => (
          <label key={o.scope} className="al-scope">
            <input type="radio" name={name} checked={value === o.scope} onChange={() => onChange(o.scope)} />
            <span className="al-scope-text">
              <span>{o.title}</span>
              <span className="muted small">{o.note}</span>
            </span>
            <span className="count" aria-label={`${o.title} count`}>
              {!filter ? "" : counts === null ? "…" : counts[o.scope] === undefined ? "after Write" : counts[o.scope]!.toLocaleString()}
            </span>
          </label>
        ))}
      </div>
      {parent === null && <p className="muted small">At the top level a filter can only look in the whole archive. Inside another album it can also look within that album.</p>}
    </div>
  );
}

export interface ParentOption {
  id: number | null;
  path: string;
}

/** Put it in: Top level, then every album (chips). */
export function ParentChips({ options, value, onChange }: { options: ParentOption[]; value: number | null; onChange: (id: number | null) => void }) {
  return (
    <div className="al-section">
      <div className="al-head">
        <strong>Put it in</strong>
      </div>
      <div className="al-chips" role="radiogroup" aria-label="Put it in">
        {options.map((o) => (
          <button key={o.id ?? "top"} role="radio" aria-checked={value === o.id} className={`al-chip${value === o.id ? " on" : ""}`} onClick={() => onChange(o.id)}>
            {o.path}
          </button>
        ))}
      </div>
    </div>
  );
}

let savedCache: Promise<SavedFilterInfo[]> | null = null;
export function loadSavedFilters(fresh = false): Promise<SavedFilterInfo[]> {
  if (fresh || !savedCache) {
    savedCache = call("filters/list_saved_filters", { page_size: 1000 }).then((p) => p.items);
    savedCache.catch(() => (savedCache = null));
  }
  return savedCache;
}

export function SavedFilterPicker({ value, onChange, onBuild, label = "Saved filter", choose = "Choose a saved filter" }: {
  value: number | null;
  onChange: (id: number) => void;
  /** Build or change the filter right here (the album editor); without it, Saved filters is named. */
  onBuild?: () => void;
  label?: string;
  choose?: string;
}) {
  const [list, setList] = useState<SavedFilterInfo[] | null>(null);
  useEffect(() => {
    let live = true;
    loadSavedFilters(true)
      .then((l) => live && setList(l))
      .catch(() => live && setList([]));
    return () => {
      live = false;
    };
  }, [value]);
  const chosen = list?.find((f) => f.filter_id === value);
  const used = chosen?.used_in_count ?? 0;
  return (
    <div className="al-section">
      {label && (
        <div className="al-head">
          <strong>{label}</strong>
          {value === null && <span className="al-amber">Choose one</span>}
        </div>
      )}
      <label className="al-filter-pick">
        <FilterIcon size={14} aria-hidden="true" />
        <select aria-label={label || choose} value={value ?? ""} onChange={(e) => e.target.value && onChange(Number(e.target.value))}>
          <option value="">{list === null ? "Loading…" : list.length ? choose : "No saved filters yet"}</option>
          {(list ?? []).map((f) => (
            <option key={f.filter_id} value={f.filter_id}>
              {f.name}
            </option>
          ))}
        </select>
        {chosen && <span className="muted">{used ? `Used in ${used} album${used === 1 ? "" : "s"}` : "Not used by an album"}</span>}
        <ChevronDown size={14} aria-hidden="true" />
      </label>
      {onBuild ? (
        <button className="link al-add" onClick={onBuild}>
          {value === null ? (
            <>
              <Plus size={13} /> Build its filter here…
            </>
          ) : (
            "Edit this filter…"
          )}
        </button>
      ) : (
        label && <p className="muted small">Saved filters are made and changed in Review › Saved filters….</p>
      )}
    </div>
  );
}

/** The saved filter's rules, for counting where it looks. */
export function useSavedFilter(filterId: number | null, version = 0): Filter | null {
  const [filter, setFilter] = useState<Filter | null>(null);
  useEffect(() => {
    let live = true;
    setFilter(null);
    if (filterId === null) return;
    call("filters/get_saved_filter", { filter_id: filterId })
      .then((f) => live && setFilter(f.filter))
      .catch(() => live && setFilter(null));
    return () => {
      live = false;
    };
  }, [filterId, version]);
  return filter;
}

/** The app's one switch (components/Switch). */
export { Switch } from "../components/Switch";
