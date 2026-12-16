/**
 * Smaller windows of Photo Review: the tabs row, the Saved filters window, the keyboard
 * shortcuts list (?), Appearance (theme), and the right-click menu on photos.
 */
import { useEffect, useState, type ReactNode } from "react";
import { call } from "../api/client";
import { COLOURS } from "../api/filters";
import type { ColourLabel, SavedFilterInfo, ViewerTab } from "../api/types";
import { useNotices } from "../state/notices";
import type { ThemeChoice } from "../theme/useTheme";
import { COLOUR_HEX } from "./PhotoCell";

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

export function Modal({ title, onClose, children, foot, className }: { title: string; onClose: () => void; children: ReactNode; foot?: ReactNode; className?: string }) {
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

/** Saved filters window: system filters first; system ones can only be copied; a filter in use cannot be deleted. */
export function SavedFiltersWindow({ onOpen, onClose }: { onOpen: (f: SavedFilterInfo) => void; onClose: () => void }) {
  const { notify, fail } = useNotices();
  const [list, setList] = useState<SavedFilterInfo[] | null>(null);
  const [renaming, setRenaming] = useState<{ id: number; name: string } | null>(null);
  const [token, setToken] = useState(0);

  useEffect(() => {
    call("filters/list_saved_filters", { page_size: 500 })
      .then((p) => setList(p.items))
      .catch((e) => {
        fail(e, "Saved filters");
        setList([]);
      });
  }, [token, fail]);

  const reload = () => setToken((t) => t + 1);

  return (
    <Modal title="Saved filters" onClose={onClose} className="saved-window">
      {!list ? (
        <div className="muted">Loading…</div>
      ) : !list.length ? (
        <div className="muted">No saved filters yet. Build one with the filter bar or the filter window, then Save.</div>
      ) : (
        <table className="table">
          <thead>
            <tr>
              <th>Name</th>
              <th>Used in</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {list.map((f) => (
              <tr key={f.filter_id}>
                <td>
                  {renaming?.id === f.filter_id ? (
                    <input
                      className="input"
                      autoFocus
                      aria-label="New name"
                      value={renaming.name}
                      onChange={(e) => setRenaming({ id: f.filter_id, name: e.target.value })}
                      onKeyDown={async (e) => {
                        e.stopPropagation();
                        if (e.key === "Enter") {
                          try {
                            await call("filters/update_saved_filter", { filter_id: f.filter_id, name: renaming.name });
                            setRenaming(null);
                            reload();
                          } catch (err) {
                            fail(err, "Rename");
                          }
                        }
                        if (e.key === "Escape") setRenaming(null);
                      }}
                    />
                  ) : (
                    <>
                      <strong>{f.name}</strong> {f.is_system && <span className="tag-suggested">system</span>}
                      {f.description && <div className="muted small">{f.description}</div>}
                    </>
                  )}
                </td>
                <td className="muted">{f.used_in_count ? `${f.used_in_count} album${f.used_in_count === 1 ? "" : "s"}` : "—"}</td>
                <td className="row-gap end">
                  <button className="btn primary" onClick={() => onOpen(f)}>
                    Show photos
                  </button>
                  <button
                    className="btn"
                    onClick={async () => {
                      try {
                        await call("filters/create_saved_filter_copy", { filter_id: f.filter_id, name: `${f.name} (copy)` });
                        reload();
                      } catch (e) {
                        fail(e, "Copy");
                      }
                    }}
                  >
                    Copy
                  </button>
                  <button
                    className="btn"
                    onClick={() => (f.is_system ? notify("System filters can only be copied: make a copy and change that.") : setRenaming({ id: f.filter_id, name: f.name }))}
                  >
                    Rename
                  </button>
                  <button
                    className="btn danger"
                    onClick={async () => {
                      if (f.is_system) return notify("System filters cannot be deleted.");
                      if (f.used_in_count) return notify(`“${f.name}” is used by ${f.used_in_count} album(s), so it cannot be deleted. Change those albums first.`);
                      try {
                        await call("filters/delete_saved_filter", { filter_id: f.filter_id });
                        notify(`“${f.name}” deleted`, "done");
                        reload();
                      } catch (e) {
                        fail(e, "Delete");
                      }
                    }}
                  >
                    Delete
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </Modal>
  );
}

const KEYS: [string, string][] = [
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

export function Appearance({ choice, onChoose, onClose }: { choice: ThemeChoice; onChoose: (c: ThemeChoice) => void; onClose: () => void }) {
  const options: [ThemeChoice, string, string][] = [
    ["system", "Match the system", "Follows this computer's light or dark setting"],
    ["dark", "Dark", "The app's own look"],
    ["light", "Light", "A full light theme"],
  ];
  return (
    <Modal title="Settings › Appearance" onClose={onClose}>
      <div className="muted small">Saved as you change it, on this device only.</div>
      <div className="answers" role="radiogroup" aria-label="Theme">
        {options.map(([v, label, why]) => (
          <label key={v} className={`answer${choice === v ? " picked" : ""}`}>
            <input type="radio" name="theme" checked={choice === v} onChange={() => onChoose(v)} />
            <span className="answer-text">
              <strong>{label}</strong>
              <span className="muted">{why}</span>
            </span>
          </label>
        ))}
      </div>
    </Modal>
  );
}

export interface ContextActions {
  setRating: (n: number) => void;
  setColour: (c: ColourLabel | null) => void;
  favourite: () => void;
  redX: () => void;
  openLarge: () => void;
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
        {item("Red X", actions.redX, "D")}
        {item("Correct date", () => actions.notBuilt("Correct date for several photos"), "C")}
        {item("Add to album…", () => actions.notBuilt("Add to album"), "A")}
        {item("Tag…", () => actions.notBuilt("Tagging several photos"))}
        {item("Rotate", () => actions.notBuilt("Rotate"), "R")}
        {item("Delete", () => actions.notBuilt("Delete marked photos"), "Del")}
        {item("Open large", actions.openLarge, "Space")}
      </ul>
    </div>
  );
}
