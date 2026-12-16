/**
 * The filter window (Spec 7, Filter window), Ctrl+F: the shared rule builder (FilterBuilder) in a
 * dialog. The plain-English sentence and the photo count update as choices change. Show photos
 * applies it; Save saves it.
 */
import { useEffect, useState } from "react";
import { call } from "../api/client";
import { combineFilters, makeFilter } from "../api/filters";
import type { Filter } from "../api/types";
import { useNotices } from "../state/notices";
import { FilterBuilder, useFilterPreview } from "./FilterBuilder";

interface Props {
  initial: Filter | null;
  /** The sidebar node's filter, combined with this one for the count. */
  base: Filter | null;
  onShow: (f: Filter | null) => void;
  onClose: () => void;
}

export function FilterWindow({ initial, base, onShow, onClose }: Props) {
  const { notify, fail } = useNotices();
  const [draft, setDraft] = useState<Filter>(initial ?? makeFilter());
  const [find, setFind] = useState("");
  const preview = useFilterPreview(draft, base);
  const [saveName, setSaveName] = useState<string | null>(null);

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

  return (
    <div className="modal-back" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="modal filter-window" role="dialog" aria-label="Filter" aria-modal="true">
        <div className="modal-head">
          <strong>Filter</strong>
          <input className="input find" placeholder="Find a filter" aria-label="Find a filter" value={find} onChange={(e) => setFind(e.target.value)} onKeyDown={(e) => e.stopPropagation()} />
          <span className="muted">📌 Pinned filters stay on the bar</span>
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
          <strong>
            {preview.count === null ? "…" : preview.count.toLocaleString()}
            {preview.total !== null ? ` of ${preview.total.toLocaleString()}` : ""} photos
          </strong>
          <button className="link" onClick={() => setDraft(makeFilter())}>
            Clear all
          </button>
          <span className="spacer" />
          {saveName === null ? (
            <button className="btn ghost" onClick={() => setSaveName("")}>
              Save as filter
            </button>
          ) : (
            <span className="row-gap">
              <input className="input" autoFocus placeholder="Name" aria-label="Name of the saved filter" value={saveName} onChange={(e) => setSaveName(e.target.value)} onKeyDown={(e) => e.stopPropagation()} />
              <button
                className="btn"
                onClick={async () => {
                  if (!saveName.trim()) return notify("Give the filter a name first.");
                  try {
                    const f = await call("filters/create_saved_filter", { name: saveName.trim(), filter: combineFilters(base, draft) ?? makeFilter() });
                    notify(`Saved as “${f.name}”`, "done");
                    setSaveName(null);
                  } catch (e) {
                    fail(e, "Save as filter");
                  }
                }}
              >
                Save
              </button>
            </span>
          )}
          <button className="btn" onClick={onClose}>
            Cancel
          </button>
          <button className="btn primary" onClick={() => onShow(draft.root.items.length ? draft : null)}>
            Show photos
          </button>
        </div>
      </div>
    </div>
  );
}
