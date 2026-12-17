/**
 * Smaller windows of Photo Review: the tabs row, the keyboard
 * shortcuts list (?), and the right-click menu on photos.
 */
import { useEffect, type ReactNode } from "react";
import { COLOURS } from "../api/filters";
import type { ColourLabel, ViewerTab } from "../api/types";
import { COLOUR_HEX } from "./PhotoCell";
import { BackToPhotos } from "./BackToPhotos";

export function TabsBar({ tabs, active, onSelect, onClose, onNew }: {
  tabs: ViewerTab[];
  active: number | null;
  onSelect: (id: number) => void;
  onClose: (id: number) => void;
  onNew: () => void;
}) {
  return (
    <div className="tabs" role="tablist" aria-label="Tabs">
      {tabs.map((t) => (
        <div key={t.tab_id} className={`tab${t.tab_id === active ? " active" : ""}`}>
          <button role="tab" aria-selected={t.tab_id === active} className="tab-btn" onClick={() => onSelect(t.tab_id)}>
            {t.pinned && <span aria-label="pinned">📌 </span>}
            {t.title}
          </button>
          <button className="tab-x" aria-label={`Close ${t.title}`} onClick={() => onClose(t.tab_id)}>
            ×
          </button>
        </div>
      ))}
      <button className="tab-new" aria-label="New tab" onClick={onNew}>
        +
      </button>
    </div>
  );
}

/** A dialog. `back`: it is a window over the photo grid, so it shows Back to photos at the top left. */
export function Modal({ title, onClose, children, foot, className, back = false }: { title: string; onClose: () => void; children: ReactNode; foot?: ReactNode; className?: string; back?: boolean }) {
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        onClose();
      }
    };
    window.addEventListener("keydown", key, true);
    return () => window.removeEventListener("keydown", key, true);
  }, [onClose]);
  return (
    <div className="modal-back" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className={`modal${className ? ` ${className}` : ""}`} role="dialog" aria-label={title} aria-modal="true">
        <div className="modal-head">
          {back && <BackToPhotos onBack={onClose} escHint />}
          <strong>{title}</strong>
          <span className="spacer" />
          <button className="btn ghost" aria-label="Close" onClick={onClose}>
            ×
          </button>
        </div>
        <div className="modal-body">{children}</div>
        {foot && <div className="modal-foot">{foot}</div>}
      </div>
    </div>
  );
}

/** The Saved filters window lives with the album screens (boards FilterList…FilterDelete). */
export { SavedFiltersWindow } from "../albums/SavedFilters";

/** Every Photo Review key, by task: the ? window and Help's Keyboard shortcuts page both show this list. */
export const KEYS: [string, string][] = [
  ["Arrow keys", "Move between photos"],
  ["Click, Ctrl+click, Shift+click", "Select one, add one, select a range"],
  ["Esc", "Clear the selection, or go back from the large view"],
  ["Space, double-click", "Open or close the large view"],
  ["1–5, 0", "Set stars, clear stars"],
  ["F", "Favourite on or off"],
  ["D", "Red X on or off"],
  ["Ctrl+F", "Filter window"],
  ["Ctrl+K", "Search"],
  ["Ctrl+,", "Settings"],
  ["F1, ?", "Help; ? shows every key"],
  ["I", "Show or hide details in the large view"],
  ["N", "Next photo with an issue"],
  ["Ctrl + and Ctrl −", "Thumbnail size in the grid; zoom in the large view"],
  ["Ctrl 0", "Medium thumbnails; fit to screen in the large view"],
  ["Ctrl+A", "Select every loaded photo"],
  ["Ctrl+Z", "Undo the last marks change"],
  ["Ctrl+I", "Import window"],
  ["E", "Edit the photo"],
  ["U", "Underwater fix"],
  ["C", "Compare side by side"],
  ["A", "Add to album"],
  ["M", "Map"],
];

export function KeysHelp({ onClose }: { onClose: () => void }) {
  return (
    <Modal title="Keyboard shortcuts" onClose={onClose}>
      <table className="table keys">
        <tbody>
          {KEYS.map(([k, w]) => (
            <tr key={k}>
              <td>
                <span className="kbd big">{k}</span>
              </td>
              <td>{w}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Modal>
  );
}

export interface ContextActions {
  setRating: (n: number) => void;
  setColour: (c: ColourLabel | null) => void;
  favourite: () => void;
  redX: () => void;
  openLarge: () => void;
  /** Add to album… for these photos (the album screens). */
  addToAlbum: () => void;
  /** Delete marked photos…: the red-X photos, or an offer to mark these. */
  deleteMarked: () => void;
  notBuilt: (what: string) => void;
}

export function PhotoMenu({ x, y, count, actions, onClose }: { x: number; y: number; count: number; actions: ContextActions; onClose: () => void }) {
  useEffect(() => {
    const close = () => onClose();
    const t = setTimeout(() => document.addEventListener("mousedown", close), 0);
    const key = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", key);
    return () => {
      clearTimeout(t);
      document.removeEventListener("mousedown", close);
      window.removeEventListener("keydown", key);
    };
  }, [onClose]);
  const item = (label: string, run: () => void, keys?: string) => (
    <li>
      <button
        className="menu-item"
        onMouseDown={(e) => e.stopPropagation()}
        onClick={() => {
          run();
          onClose();
        }}
      >
        <span className="menu-label">{label}</span>
        {keys && <span className="menu-keys">{keys}</span>}
      </button>
    </li>
  );
  return (
    <div className="popover menu-list context" style={{ position: "fixed", left: x, top: y }} role="menu" onMouseDown={(e) => e.stopPropagation()}>
      {count > 1 && <div className="menu-heading">{count} photos</div>}
      <div className="stars ctx" role="group" aria-label="Stars">
        {[0, 1, 2, 3, 4, 5].map((n) => (
          <button key={n} className="star" onClick={() => { actions.setRating(n); onClose(); }}>
            {n === 0 ? "☆0" : `★${n}`}
          </button>
        ))}
      </div>
      <div className="colours ctx">
        {COLOURS.map((c) => (
          <button key={c} className="colour" aria-label={c} style={{ background: COLOUR_HEX[c] }} onClick={() => { actions.setColour(c); onClose(); }} />
        ))}
        <button className="link small" onClick={() => { actions.setColour(null); onClose(); }}>
          none
        </button>
      </div>
      <ul>
        {item("Favourite", actions.favourite, "F")}
        {item("Mark for delete (red X)", actions.redX, "D")}
        {item("Correct date", () => actions.notBuilt("Correct date for several photos"), "C")}
        {item("Add to album…", actions.addToAlbum, "A")}
        {item("Tag…", () => actions.notBuilt("Tagging several photos"))}
        {item("Rotate", () => actions.notBuilt("Rotate"), "R")}
        {item("Delete marked photos…", actions.deleteMarked, "Del")}
        {item("Open large", actions.openLarge, "Space")}
      </ul>
    </div>
  );
}
