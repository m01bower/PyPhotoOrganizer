/**
 * Pieces the album screens share: "Where its filter looks" with a photo count on every choice
 * (there is no default), "Put it in" (where in the tree) and the saved filter picker.
 */
import { ChevronDown, Filter as FilterIcon, Plus } from "lucide-react";
import { useEffect, useRef, useState } from "react";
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

export function SavedFilterPicker({
  value,
  onChange,
  onBuild,
  onUseReview,
  label = "Saved filter",
  choose = "Choose a saved filter",
  version = 0,
}: {
  value: number | null;
  onChange: (id: number) => void;
  /** Build a new filter, or change this one, right here (the album editor); without it, Saved filters is named. */
  onBuild?: () => void;
  /** Photo Review had a filter applied when the album editor opened: offer it. */
  onUseReview?: () => void;
  label?: string;
  choose?: string;
  /** Bumped when a filter was saved, so the list is read again. */
  version?: number;
}) {
  const [list, setList] = useState<SavedFilterInfo[] | null>(null);
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    let live = true;
    loadSavedFilters(true)
      .then((l) => live && setList(l))
      .catch(() => live && setList([]));
    return () => {
      live = false;
    };
  }, [value, version]);
  useEffect(() => {
    if (!open) return;
    const away = (e: MouseEvent) => box.current && !box.current.contains(e.target as Node) && setOpen(false);
    const key = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      e.stopPropagation();
      setOpen(false);
    };
    document.addEventListener("mousedown", away);
    window.addEventListener("keydown", key, true);
    return () => {
      document.removeEventListener("mousedown", away);
      window.removeEventListener("keydown", key, true);
    };
  }, [open]);
  const chosen = list?.find((f) => f.filter_id === value);
  const usedWords = (n: number) => (n ? `Used in ${n} album${n === 1 ? "" : "s"}` : "Not used yet");
  const system = (list ?? []).filter((f) => f.is_system);
  const own = (list ?? []).filter((f) => !f.is_system);
  const pick = (id: number) => {
    setOpen(false);
    onChange(id);
  };
  const option = (f: SavedFilterInfo) => (
    <button
      key={f.filter_id}
      role="option"
      aria-selected={f.filter_id === value}
      className={`al-fp-opt${f.filter_id === value ? " on" : ""}`}
      onClick={() => pick(f.filter_id)}
    >
      <span className="al-fp-name">{f.name}</span>
      <span className="muted">{usedWords(f.used_in_count)}</span>
    </button>
  );
  return (
    <div className="al-section">
      {label && (
        <div className="al-head">
          <strong>{label}</strong>
          {value === null && <span className="al-amber">Choose one</span>}
        </div>
      )}
      <div className="al-fp" ref={box}>
        <button className="al-filter-pick" aria-label={label || choose} aria-haspopup="listbox" aria-expanded={open} onClick={() => setOpen(!open)}>
          <FilterIcon size={14} aria-hidden="true" />
          <span className={`al-fp-name${chosen ? "" : " muted"}`}>{chosen ? chosen.name : list === null ? "Loading…" : choose}</span>
          {chosen && <span className="muted">{usedWords(chosen.used_in_count)}</span>}
          <ChevronDown size={14} aria-hidden="true" />
        </button>
        {open && (
          <div className="al-fp-list" role="listbox" aria-label={label || choose}>
            {list === null && <div className="al-fp-note">Loading…</div>}
            <div className="al-fp-group">Yours</div>
            {own.length ? own.map(option) : <div className="al-fp-note">None yet. A filter you build here is kept for other albums and Photo Review too.</div>}
            {system.length > 0 && (
              <>
                <div className="al-fp-group">Review lists that come with the app</div>
                <div className="al-fp-note">Needs review's lists. An album on one changes as you review its photos.</div>
              </>
            )}
            {system.map(option)}
            <div className="al-fp-foot">
              {onUseReview && (
                <button role="option" aria-selected={false} className="al-fp-opt al-fp-act" onClick={() => (setOpen(false), onUseReview())}>
                  <span className="al-fp-name">Use the filter from Photo Review</span>
                </button>
              )}
              {onBuild ? (
                <button role="option" aria-selected={false} className="al-fp-opt al-fp-act" onClick={() => (setOpen(false), onBuild())}>
                  <span className="al-fp-name">+ Build a new filter here…</span>
                </button>
              ) : (
                <div className="al-fp-note">New filters are made in Photo Review or the Saved filters window.</div>
              )}
            </div>
          </div>
        )}
      </div>
      {onBuild &&
        (value === null ? (
          <div className="al-fp-help">
            <span className="muted">The filter decides which photos are in the album. Choose one above, or</span>
            <button className="link al-add" onClick={onBuild}>
              <Plus size={13} aria-hidden="true" /> Build a new filter here…
            </button>
          </div>
        ) : (
          <button className="link al-add" onClick={onBuild}>
            Edit this filter…
          </button>
        ))}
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
