/**
 * The tool bar under the photos (CC-081, operator 2026-12-19): the old Quick edits of the right panel, moved
 * under the grid so they act on the chosen photo or photos, with the other everyday actions beside them:
 * Quick Fix, Red-eye, Straighten, Rotate, Edit, Underwater fix, Title, Tags, Dates, Add to album and Delete
 * mark. One row about 36 px high, an icon beside each name; the tools the middle pane has no room for are
 * behind More, the least used ones first (TOOLS_BY_USE, components/fitBar.tsx).
 * - It shows under the Photos grid and under an album's photos, on unless turned off.
 * - Its × hides it and says how to get it back ("Tool bar hidden. Turn it back on in Settings, or press …"),
 *   with Undo. Settings › Appearance › Photo grid, the View choices above the grid ("Tool bar") and the key
 *   (TOOL_BAR_KEY; Ctrl+B already shows and hides the sidebar) turn it on and off again.
 * - Each button does what the right-click menu and the keys do (one handler for all). Buttons are never
 *   greyed out (the repository's UI rule): with no photo chosen, or several where one is needed, the click says
 *   so in plain words.
 */
import { useTagsOn } from "../settings/holidaysFeature";
import { CalendarDays, Eye, FolderPlus, Pencil, RotateCw, Ruler, Tag, Type, Wand2, Waves, X, type LucideIcon } from "lucide-react";
import { useCallback, useEffect, useSyncExternalStore } from "react";
import { readShowToolBar, saveShowToolBar, subscribeShowToolBar } from "../settings/appearance";
import { isTyping } from "../import/words";
import { frontWindow, gridCovered, menuOpen, windowOver } from "../state/keyScope";
import { useNotices, type Tone } from "../state/notices";
import { CloseButton } from "./CloseButton";
import { FitGhost, MoreMenu, useFitBar } from "./fitBar";

/** The key that shows and hides the tool bar (Settings › Keys can change it; a changed key arrives as this). */
export const TOOL_BAR_KEY = "Ctrl+E";
const KEY_LETTER = "e";

export const HIDDEN_WORDS = `Tool bar hidden. Turn it back on in Settings, or press ${TOOL_BAR_KEY}.`;
export const BACK_WORDS = "The tool bar is back under the photos.";
export const SHOWN_WORDS = "Tool bar shown under the photos.";
/** The key pressed in the large view or Compare side by side, where there is no tool bar (26 Dec 2026). */
export const NOT_HERE_WORDS = "The tool bar is on the photo grid. Go back to the photos to use it.";
/** Windows in front of the grid that have no tool bar but where the key should still answer. */
const NO_TOOL_BAR_HERE = ".large-view, .compare-view";

export function useShowToolBar(): boolean {
  return useSyncExternalStore(subscribeShowToolBar, readShowToolBar, readShowToolBar);
}

type Notify = (text: string, tone?: Tone, action?: { label: string; run: () => unknown }) => void;

/** Hide the bar and say how to get it back, with Undo. */
export function hideToolBar(notify: Notify): void {
  saveShowToolBar(false);
  notify(HIDDEN_WORDS, "info", {
    label: "Undo",
    run: () => {
      saveShowToolBar(true);
      return BACK_WORDS;
    },
  });
}

/** Show or hide the bar, saying what happened. */
export function toggleToolBar(notify: Notify): void {
  if (readShowToolBar()) hideToolBar(notify);
  else {
    saveShowToolBar(true);
    notify(SHOWN_WORDS, "info");
  }
}

/** The key that shows and hides the bar, from any grid (not while typing or with a window over the screen). In the
 * large view and Compare side by side it says where the tool bar is instead of doing nothing. */
export function useToolBarKey(): void {
  const { notify } = useNotices();
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey) || e.altKey || e.shiftKey || e.defaultPrevented || e.key.toLowerCase() !== KEY_LETTER) return;
      if (isTyping(e.target)) return;
      const front = frontWindow();
      if (front?.matches(NO_TOOL_BAR_HERE) && !menuOpen()) {
        e.preventDefault();
        notify(NOT_HERE_WORDS, "info");
        return;
      }
      if (windowOver(null) || gridCovered()) return;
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
  edit: (ids: number[]) => void;
  /** Red-eye and Straighten are tools of the edit view: it opens with that tool chosen. */
  redEye: (ids: number[]) => void;
  straighten: (ids: number[]) => void;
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

/** The tools from the one used most to the one used least: when the bar is too narrow for all of them the last
 * ones go behind More, in this order. */
export const TOOLS_BY_USE = ["Rotate", "Red X", "Edit", "Title", "Dates", "Tags", "Add to album", "Quick Fix", "Straighten", "Red-eye", "Underwater fix"];

function ToolFace({ t }: { t: Tool }) {
  return (
    <>
      <span className="quick-icon">
        <t.Icon size={18} aria-hidden="true" />
        {t.keyHint && t.keyHint.length === 1 && <span className="kbd">{t.keyHint}</span>}
      </span>
      <span>{t.name}</span>
    </>
  );
}

export function PhotoToolBar({ ids, actions }: { ids: number[]; actions: ToolBarActions }) {
  const on = useShowToolBar();
  const { notify } = useNotices();
  const fit = useFitBar(TOOLS_BY_USE);
  const tagsOn = useTagsOn();
  const every: Tool[] = [
    { name: "Quick Fix", Icon: Wand2, run: actions.quickFix, tip: "Better light and colour in one click" },
    { name: "Red-eye", Icon: Eye, run: actions.redEye, one: true, tip: "Finds red eyes and fixes them; click any it missed" },
    { name: "Straighten", Icon: Ruler, run: actions.straighten, one: true, tip: "Opens the edit view at Straighten" },
    { name: "Rotate", Icon: RotateCw, run: actions.rotate, keyHint: "R", tip: "Turn a quarter to the right" },
    { name: "Edit", Icon: Pencil, run: actions.edit, keyHint: "E", one: true, tip: "Crop, light, colour and more" },
    { name: "Underwater fix", Icon: Waves, run: actions.underwater, keyHint: "U", tip: "Fix the colours of underwater photos" },
    { name: "Title", Icon: Type, run: actions.title, keyHint: "Enter", tip: "Give a title and caption" },
    { name: "Tags", Icon: Tag, run: actions.tags, keyHint: "T", tip: "Add or remove tags" },
    { name: "Dates", Icon: CalendarDays, run: actions.dates, keyHint: "D", tip: "Check or correct the date" },
    { name: "Add to album", Icon: FolderPlus, run: actions.addToAlbum, keyHint: "A", tip: "Put the photos in an album" },
    { name: "Red X", Icon: X, run: actions.deleteMark, keyHint: "X", tip: "Red X: delete it later, or take the Red X off", className: "tool-delete" },
  ];
  const tools = every.filter((t) => t.name !== "Tags" || tagsOn);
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
      <FitGhost ghostRef={fit.ghostRef} className="quick tool" items={tools.map((t) => ({ name: t.name, face: <ToolFace t={t} /> }))} />
      <div className="photo-toolbar-tools" ref={fit.rowRef}>
        {tools.filter((t) => !fit.hidden.includes(t.name)).map((t) => (
          <button
            key={t.name}
            type="button"
            className={`quick tool${t.className ? ` ${t.className}` : ""}`}
            title={`${t.tip}${t.keyHint ? ` (${t.keyHint})` : ""}${t.one ? ". One photo at a time" : ""}`}
            onClick={() => click(t)}
          >
            <ToolFace t={t} />
          </button>
        ))}
        <MoreMenu
          className="quick tool"
          items={fit.hidden.flatMap((name) => tools.filter((t) => t.name === name)).map((t) => ({
            name: t.name,
            icon: <t.Icon size={20} className={t.className} aria-hidden="true" />,
            keys: t.keyHint,
            tip: t.one ? `${t.tip}. One photo at a time` : t.tip,
            run: () => click(t),
          }))}
        />
      </div>
      <CloseButton className="photo-toolbar-close" label="Hide the tool bar" esc={false} onClose={() => hideToolBar(notify)} />
    </div>
  );
}
