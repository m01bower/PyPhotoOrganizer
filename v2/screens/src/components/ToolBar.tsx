/**
 * The tool bar under the photos (CC-081, operator 2026-12-19): the old Quick edits of the right panel, moved
 * under the grid so they act on the chosen photo or photos, with the other everyday actions beside them:
 * Quick Fix, Red-eye, Straighten, Rotate, Edit, Underwater fix, Title, Tags, Dates, Add to album and Delete
 * mark. Big icon buttons with their names under them, as Quick edits had.
 * - It shows under the Photos grid and under an album's photos, on unless turned off.
 * - Its × hides it and says how to get it back ("Tool bar hidden. Turn it back on in Settings, or press …"),
 *   with Undo. Settings › Appearance › Photo grid, the View choices above the grid ("Tool bar") and the key
 *   (TOOL_BAR_KEY; Ctrl+B already shows and hides the sidebar) turn it on and off again.
 * - Each button does what the right-click menu and the keys do (one handler for all). Buttons are never
 *   greyed out (the repository's UI rule): with no photo chosen, or several where one is needed, the click says
 *   so in plain words.
 */
import { CalendarDays, Eye, FolderPlus, Pencil, RotateCw, Ruler, Tag, Type, Wand2, Waves, X, type LucideIcon } from "lucide-react";
import { useCallback, useEffect, useSyncExternalStore } from "react";
import { readShowToolBar, saveShowToolBar, subscribeShowToolBar } from "../settings/appearance";
import { isTyping } from "../import/words";
import { topWindowOpen } from "../state/keyScope";
import { useNotices, type Tone } from "../state/notices";
import { CloseButton } from "./CloseButton";

/** The key that shows and hides the tool bar (Settings › Keys can change it; a changed key arrives as this). */
export const TOOL_BAR_KEY = "Ctrl+E";
const KEY_LETTER = "e";

export const HIDDEN_WORDS = `Tool bar hidden. Turn it back on in Settings, or press ${TOOL_BAR_KEY}.`;
export const SHOWN_WORDS = "Tool bar shown under the photos.";

export function useShowToolBar(): boolean {
  return useSyncExternalStore(subscribeShowToolBar, readShowToolBar, readShowToolBar);
}

type Notify = (text: string, tone?: Tone, action?: { label: string; run: () => void }) => void;

/** Hide the bar and say how to get it back, with Undo. */
export function hideToolBar(notify: Notify): void {
  saveShowToolBar(false);
  notify(HIDDEN_WORDS, "info", { label: "Undo", run: () => saveShowToolBar(true) });
}

/** Show or hide the bar, saying what happened. */
export function toggleToolBar(notify: Notify): void {
  if (readShowToolBar()) hideToolBar(notify);
  else {
    saveShowToolBar(true);
    notify(SHOWN_WORDS, "info");
  }
}

/** The key that shows and hides the bar, from any grid (not while typing or with a window over the screen). */
export function useToolBarKey(): void {
  const { notify } = useNotices();
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey) || e.altKey || e.shiftKey || e.defaultPrevented || e.key.toLowerCase() !== KEY_LETTER) return;
      if (isTyping(e.target) || topWindowOpen()) return;
      if (document.querySelector(".popover, .modal-back, .al-pop-back, .compare-view, .ed-view, .uw-view, .similar-back, .large-view")) return;
      e.preventDefault();
      toggleToolBar(notify);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [notify]);
}

/** What each button does with the chosen photos. */
export interface ToolBarActions {
  quickFix: (ids: number[]) => void;
  /** Red-eye and Straighten are tools of the edit view. */
  edit: (ids: number[]) => void;
  rotate: (ids: number[]) => void;
  underwater: (ids: number[]) => void;
  title: (ids: number[]) => void;
  tags: (ids: number[]) => void;
  dates: (ids: number[]) => void;
  addToAlbum: (ids: number[]) => void;
  deleteMark: (ids: number[]) => void;
}

interface Tool {
  name: string;
  Icon: LucideIcon;
  run: (ids: number[]) => void;
  /** The key that does the same, shown on the button. */
  keyHint?: string;
  /** What the tooltip adds. */
  tip: string;
  /** It works on one photo at a time. */
  one?: boolean;
  className?: string;
}

export function PhotoToolBar({ ids, actions }: { ids: number[]; actions: ToolBarActions }) {
  const on = useShowToolBar();
  const { notify } = useNotices();
  const tools: Tool[] = [
    { name: "Quick Fix", Icon: Wand2, run: actions.quickFix, tip: "Better light and colour in one click" },
    { name: "Red-eye", Icon: Eye, run: actions.edit, one: true, tip: "Opens the edit view at Red-eye" },
    { name: "Straighten", Icon: Ruler, run: actions.edit, one: true, tip: "Opens the edit view to straighten" },
    { name: "Rotate", Icon: RotateCw, run: actions.rotate, keyHint: "R", tip: "Turn a quarter to the right" },
    { name: "Edit", Icon: Pencil, run: actions.edit, keyHint: "E", one: true, tip: "Crop, light, colour and more" },
    { name: "Underwater fix", Icon: Waves, run: actions.underwater, keyHint: "U", tip: "Fix the colours of underwater photos" },
    { name: "Title", Icon: Type, run: actions.title, keyHint: "Enter", tip: "Give a title and caption" },
    { name: "Tags", Icon: Tag, run: actions.tags, keyHint: "T", tip: "Add or remove tags" },
    { name: "Dates", Icon: CalendarDays, run: actions.dates, keyHint: "D", tip: "Check or correct the date" },
    { name: "Add to album", Icon: FolderPlus, run: actions.addToAlbum, keyHint: "A", tip: "Put the photos in an album" },
    { name: "Delete mark", Icon: X, run: actions.deleteMark, keyHint: "X", tip: "Mark to delete later, or unmark", className: "tool-delete" },
  ];
  const click = useCallback(
    (t: Tool) => {
      if (!ids.length) notify(`Choose a photo first: click one in the grid, then choose ${t.name}.`, "info");
      else if (t.one && ids.length > 1) notify(`${t.name} works on one photo at a time: click just one photo, then choose ${t.name}.`, "info");
      else t.run(ids);
    },
    [ids, notify],
  );
  if (!on) return null;
  const chosen = ids.length === 0 ? "No photo chosen" : ids.length === 1 ? "1 photo chosen" : `${ids.length.toLocaleString()} photos chosen`;
  return (
    <div className="photo-toolbar" role="toolbar" aria-label="Tool bar">
      <span className="photo-toolbar-count muted">{chosen}</span>
      <div className="photo-toolbar-tools">
        {tools.map((t) => (
          <button
            key={t.name}
            type="button"
            className={`quick tool${t.className ? ` ${t.className}` : ""}`}
            title={`${t.tip}${t.keyHint ? ` (${t.keyHint})` : ""}${t.one ? ". One photo at a time" : ""}`}
            onClick={() => click(t)}
          >
            <span className="quick-icon">
              <t.Icon size={18} aria-hidden="true" />
              {t.keyHint && t.keyHint.length === 1 && <span className="kbd">{t.keyHint}</span>}
            </span>
            <span>{t.name}</span>
          </button>
        ))}
      </div>
      <CloseButton className="photo-toolbar-close" label="Hide the tool bar" esc={false} onClose={() => hideToolBar(notify)} />
    </div>
  );
}
