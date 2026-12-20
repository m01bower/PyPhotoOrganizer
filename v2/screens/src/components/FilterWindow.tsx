/**
 * The filter window (Spec 7, Filter window), Ctrl+F: the shared rule builder (FilterBuilder) in a
 * dialog. The plain-English sentence and the photo count update as choices change. Show photos
 * applies it; Save as smart album keeps it as a smart album with its own copy of the rules (D-44).
 * On the Albums tab it edits a smart album's rules, so it has no Save there.
 */
import { undoTreeChange } from "../albums/albumUndo";
import { useEffect, useState } from "react";
import { Pin, Search } from "lucide-react";
import { call } from "../api/client";
import { combineFilters, filterSentence, makeFilter } from "../api/filters";
import type { Filter } from "../api/types";
import { useNotices } from "../state/notices";
import { FilterBuilder, useFilterPreview } from "./FilterBuilder";
import { windowOver } from "../state/keyScope";
import { CloseButton } from "./CloseButton";

interface Props {
  initial: Filter | null;
  /** The sidebar node's filter, combined with this one for the count. */
  base: Filter | null;
  onShow: (f: Filter | null) => void;
  onClose: () => void;
  /** Offer Save as smart album (Photos); off on the Albums tab, where the rules belong to the album. */
  canSave?: boolean;
  /** A smart album was made from it. */
  onMade?: () => void;
  /** The words of the main button. */
  showWords?: string;
}

export function FilterWindow({ initial, base, onShow, onClose, canSave = true, onMade, showWords = "Show photos" }: Props) {
  const { notify, fail } = useNotices();
  const [draft, setDraft] = useState<Filter>(initial ?? makeFilter());
  const [find, setFind] = useState("");
  const preview = useFilterPreview(draft, base);
  const [saveName, setSaveName] = useState<string | null>(null);

  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !windowOver(".filter-window")) { // what lies over it closes first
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
          <span className="find-box">
            <Search size={14} aria-hidden="true" />
            <input className="find" placeholder="Find a filter" aria-label="Find a filter" value={find} onChange={(e) => setFind(e.target.value)} onKeyDown={(e) => e.stopPropagation()} />
          </span>
          <span className="muted pinned-note">
            <Pin size={13} aria-hidden="true" /> Pinned filters stay on the bar
          </span>
          <span className="spacer" />
          <CloseButton onClose={onClose} />
        </div>
        <FilterBuilder value={draft} onChange={setDraft} find={find} />
        <div className="reads-as">
          <span className="muted">Reads as</span>
          {/* The engine judges the filter: when it cannot read it, its reason is shown instead. */}
          <span>{preview.count === null && preview.total === null && preview.sentence ? preview.sentence : filterSentence(draft)}</span>
        </div>
        <div className="modal-foot">
          <strong>
            {preview.count === null ? "…" : preview.count.toLocaleString()}
            {preview.total !== null ? ` of ${preview.total.toLocaleString()}` : ""} photos
          </strong>
          <button className="link muted-link" onClick={() => setDraft(makeFilter())}>
            Clear all
          </button>
          <span className="spacer" />
          {!canSave ? null : saveName === null ? (
            <button className="btn ghost" onClick={() => setSaveName("")}>
              Save as smart album
            </button>
          ) : (
            <span className="row-gap">
              <input className="input" autoFocus placeholder="Name this album" aria-label="Name of the smart album" value={saveName} onChange={(e) => setSaveName(e.target.value)} onKeyDown={(e) => e.stopPropagation()} />
              <button
                className="btn"
                onClick={async () => {
                  if (!saveName.trim()) return notify("Type a name for the smart album first.");
                  if (!draft.root.items.length && !base) return notify("Pick what it holds first: choose at least one rule.");
                  try {
                    const a = await call("albums/create_album_from_filter", { name: saveName.trim(), filter: combineFilters(base, draft) ?? makeFilter(), parent_id: null });
                    notify(`Made the smart album “${a.name}” with ${a.photo_count.toLocaleString()} photo${a.photo_count === 1 ? "" : "s"}. It is on the Albums tab.`, "done", { label: "Undo", run: () => undoTreeChange(a.album_id)().then(() => onMade?.()) });
                    setSaveName(null);
                    onMade?.();
                  } catch (e) {
                    fail(e, "Save as smart album");
                  }
                }}
              >
                Create smart album
              </button>
            </span>
          )}
          <button className="btn" onClick={onClose}>
            Cancel
          </button>
          <button className="btn primary" onClick={() => onShow(draft.root.items.length ? draft : null)}>
            {showWords}
          </button>
        </div>
      </div>
    </div>
  );
}
