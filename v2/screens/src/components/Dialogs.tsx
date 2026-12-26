/**
 * Smaller windows of Photo Review: the tabs row, the keyboard
 * shortcuts list (?), and the right-click menu on photos.
 */
import { useTagsOn } from "../settings/holidaysFeature";
import { Fragment, useEffect, useRef, type ReactNode } from "react";
import { useFitOnScreen } from "./useFitOnScreen";
import { keepsOwnKeys, windowOver } from "../state/keyScope";
import { COLOURS } from "../api/filters";
import type { ColourLabel, ViewerTab } from "../api/types";
import { COLOUR_HEX } from "./PhotoCell";
import { BackToPhotos } from "./BackToPhotos";
import { KEY_LIST } from "../help/keys";
import { KeysWindow } from "../help/KeysWindow";
import { X } from "lucide-react";
import { CloseButton } from "./CloseButton";
import { PhotoFileMenuItems, photoFileOpener } from "./OpenFiles";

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
            <X size={16} aria-hidden="true" />
          </button>
        </div>
      ))}
      <button className="tab-new" aria-label="New tab" onClick={onNew}>
        +
      </button>
    </div>
  );
}

/**
 * A dialog. `back`: it is a window over the photo grid, so it shows Back to photos at the top left.
 * `overTop`: it is opened from Settings, so it sits over Settings (styles.css, --z-over-top).
 * `backLabel`: the back button's words when it goes back to another window, such as "Back to Settings".
 */
export function Modal({ title, onClose, children, foot, className, back = false, overTop = false, backLabel }: { title: string; onClose: () => void; children: ReactNode; foot?: ReactNode; className?: string; back?: boolean; overTop?: boolean; backLabel?: string }) {
  const mine = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      // Esc in a control that keeps its own keys (the date picker's calendar) is that control's first
      // and with a menu or another window over this one, what lies over it closes first
      if (e.key === "Escape" && !keepsOwnKeys(e) && !windowOver(mine.current)) {
        e.stopPropagation();
        onClose();
      }
    };
    window.addEventListener("keydown", key, true);
    return () => window.removeEventListener("keydown", key, true);
  }, [onClose]);
  return (
    <div ref={mine} className={`modal-back${overTop ? " over-top" : ""}`} onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className={`modal${className ? ` ${className}` : ""}`} role="dialog" aria-label={title} aria-modal="true">
        <div className="modal-head">
          {back && <BackToPhotos onBack={onClose} label={backLabel} escHint />}
          <strong>{title}</strong>
          <span className="spacer" />
          <CloseButton onClose={onClose} />
        </div>
        <div className="modal-body">{children}</div>
        {foot && <div className="modal-foot">{foot}</div>}
      </div>
    </div>
  );
}

/** Every Photo Review key, by task (help/keys.ts): the ? window and Help's Keyboard shortcuts page both show this list. */
export const KEYS: [string, string][] = KEY_LIST;

/** The ? window: every key by task, as a full window (help/KeysWindow.tsx, board HelpKeys). */
export function KeysHelp({ onClose }: { onClose: () => void }) {
  return <KeysWindow onClose={onClose} />;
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
  /** Correct date… (D): one photo's date choice in the details panel, or one date for every photo the menu
   * acts on, with the date picker (one Undo). */
  correctDate?: () => void;
  /** Edit (E), Underwater fix (U) and Compare side by side (C): Photo Review's photo actions. */
  edit?: () => void;
  underwater?: () => void;
  compare?: () => void;
  /** Stack these (CC-102): two or more photos into one similar stack. */
  stack?: () => void;
  /** Rotate (R) a quarter turn. */
  rotate: () => void;
  /** Tag… (T): add tags to these photos (TagDialog). */
  tag: () => void;
  /** Title… (Enter): the Title in the right panel, or the Title and caption window (TitleCaption). */
  titleCaption?: () => void;
  /** All file information… (I): every field in the files (FileInfoWindow). */
  fileInfo?: () => void;
  /** Print… (Ctrl+P): the chosen photos, one on each page (PrintWindow, CC-073). */
  print?: () => void;
  /** Deselect (Esc), when several photos are chosen. */
  deselect?: () => void;
  /** Set owner… and Export… for these photos. */
  setOwner?: () => void;
  exportPhotos?: () => void;
  /** Actions the grid adds (an album's Remove from album), above Delete marked photos…. */
  more?: MenuExtra[];
}

/** An action a grid adds to the right-click menu. */
export interface MenuExtra {
  label: string;
  run: () => void;
  keys?: string;
}

/** `photoId`: the one photo the menu acts on; with it, the desktop app adds Open original and the rest (CC-056). */
export function PhotoMenu({ x, y, count, actions, onClose, photoId }: { x: number; y: number; count: number; actions: ContextActions; onClose: () => void; photoId?: number | null }) {
  const tagsOn = useTagsOn();
  const fit = useFitOnScreen<HTMLDivElement>(x, y);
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
    <div ref={fit.ref} className="popover menu-list context" style={fit.style} role="menu" onMouseDown={(e) => e.stopPropagation()}>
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
        {item("Open large", actions.openLarge, "Space")}
        {actions.edit && item("Edit", actions.edit, "E")}
        {actions.compare && item("Compare side by side", actions.compare, "C")}
        {count > 1 && actions.stack && item("Stack these", actions.stack)}
        {actions.underwater && item("Underwater fix", actions.underwater, "U")}
        <li className="sep" role="separator" />
        {item("Favourite", actions.favourite, "F")}
        {item("Red X", actions.redX, "X")}
        {item("Correct date…", actions.correctDate ?? (() => actions.notBuilt("Correct date")), "D")}
        {actions.titleCaption && item("Title…", actions.titleCaption, "Enter")}
        {tagsOn && item("Tag…", actions.tag, "T")}
        {item("Add to album…", actions.addToAlbum, "A")}
        {item("Rotate", actions.rotate, "R")}
        {actions.setOwner && item("Set owner…", actions.setOwner)}
        {actions.print && item("Print…", actions.print, "Ctrl+P")}
        {actions.exportPhotos && item("Export…", actions.exportPhotos)}
        {actions.more?.length ? <li className="sep" role="separator" /> : null}
        {actions.more?.map((m) => <Fragment key={m.label}>{item(m.label, m.run, m.keys)}</Fragment>)}
        {actions.fileInfo && item("All file information…", actions.fileInfo, "I")}
        {count === 1 && photoId != null && photoFileOpener() && <PhotoFileMenuItems photoId={photoId} onClose={onClose} />}
        <li className="sep" role="separator" />
        {item("Delete marked photos…", actions.deleteMarked, "Del")}
        {count > 1 && actions.deselect && item("Deselect all", actions.deselect, "Esc")}
      </ul>
    </div>
  );
}
