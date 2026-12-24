/**
 * The top bar (operator's decision, 2026-12-17, which replaces D-41's menu bar): plain tabs that
 * each take you to one place, with no drop-down menus, as in Picasa.
 * - left: Photos (the photo grid), Albums (the album screen), Import (the Import screen);
 * - the search field (Ctrl+K);
 * - the status line: what just happened, in one slim line in the space kept for it (state/notices.tsx);
 * - far right: Utilities, Undo (the newest change; Ctrl+Z), a gear for Settings and ? for Help.
 * Everything else is where you use it: right-click on a photo, the sidebar and
 * the keys (see TOP_BAR_HOMES in PhotoReview.tsx). The tab whose place is open is shown as chosen.
 */
import { useTagsOn } from "../settings/holidaysFeature";
import { useEffect, useRef, useState } from "react";
import { Album, CircleHelp, Download, Images, Search, Settings, Tag, Wrench } from "lucide-react";
import { call } from "../api/client";
import type { SearchSuggestion } from "../api/types";
import { StatusSlot, UndoButton } from "../state/notices";
import { MicButton } from "../voice/MicButton";

export type Place = "photos" | "albums" | "import" | "utilities";

interface Props {
  active: Place | null;
  onPlace: (p: Place) => void;
  onSettings: () => void;
  onHelp: () => void;
  onSearch: (text: string) => void;
  /** A suggestion picked from the list under the search field (CC-064: a tag is shown with its whole path,
   * "My Homes › NH" and "Paintball › NH" each on its own line, so the one meant can be picked). */
  onPick?: (s: SearchSuggestion) => void;
}

/** Suggestions as the operator types (filters.find_search_suggestions), a moment after typing stops. */
function useSuggestions(text: string): [SearchSuggestion[], () => void] {
  const [items, setItems] = useState<SearchSuggestion[]>([]);
  const ask = useRef(0);
  useEffect(() => {
    const n = ++ask.current;
    if (!text.trim()) {
      setItems([]);
      return;
    }
    const timer = setTimeout(() => {
      call("filters/find_search_suggestions", { text: text.trim(), page_size: 12 })
        .then((page) => n === ask.current && setItems(page.items))
        .catch(() => n === ask.current && setItems([]));
    }, 250);
    return () => clearTimeout(timer);
  }, [text]);
  return [items, () => setItems([])];
}

const LEFT: { key: Place; label: string; icon: typeof Images }[] = [
  { key: "photos", label: "Photos", icon: Images },
  { key: "albums", label: "Albums", icon: Album },
  { key: "import", label: "Import", icon: Download },
];

export function TopBar({ active, onPlace, onSettings, onHelp, onSearch, onPick }: Props) {
  const searchWords = useTagsOn() ? "Search photos, tags, albums and folders" : "Search photos, albums and folders";
  const [text, setText] = useState("");
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLInputElement>(null);
  const [suggestions, clearSuggestions] = useSuggestions(onPick ? text : "");
  const pick = (s: SearchSuggestion) => {
    setOpen(false);
    clearSuggestions();
    setText(s.label.replace(/^[^:]+: /, ""));
    onPick?.(s);
  };
  const tab = (key: Place, label: string, Icon: typeof Images) => (
    <button
      key={key}
      className={`top-tab${active === key ? " on" : ""}`}
      aria-current={active === key ? "page" : undefined}
      onClick={() => onPlace(key)}
    >
      <Icon size={15} aria-hidden="true" />
      {label}
    </button>
  );
  return (
    <header className="menubar topbar">
      <nav className="top-tabs" aria-label="Places">
        {LEFT.map((t) => tab(t.key, t.label, t.icon))}
      </nav>
      <form
        className="search"
        role="search"
        onSubmit={(e) => {
          e.preventDefault();
          setOpen(false);
          onSearch(text);
        }}
      >
        <Search size={14} aria-hidden="true" className="muted" />
        <input
          ref={box}
          id="search-box"
          placeholder={searchWords}
          aria-label={searchWords}
          value={text}
          onChange={(e) => {
            setText(e.target.value);
            setOpen(true);
          }}
          onKeyDown={(e) => {
            e.stopPropagation();
            if (e.key === "Escape") setOpen(false);
          }}
        />
        <MicButton box={box} value={text} what="search words" onChange={(t) => {
          setText(t);
          setOpen(true);
        }} />
        <span className="kbd">Ctrl+K</span>
        {open && suggestions.length > 0 && (
          <ul className="search-suggest" role="listbox" aria-label="Suggestions">
            {suggestions.map((s, i) => (
              <li key={`${s.kind}${s.label}${i}`} role="option" aria-selected={false}>
                <button type="button" className="search-suggest-item" onClick={() => pick(s)}>
                  {s.kind === "tag" && <Tag size={14} aria-hidden="true" className="muted" />}
                  <span className="search-suggest-label">{s.label}</span>
                  <span className="muted small">{s.count.toLocaleString()}</span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </form>
      <StatusSlot />
      <nav className="top-tabs top-right" aria-label="Tools">
        {tab("utilities", "Utilities", Wrench)}
        <UndoButton />
        <button className="top-icon" aria-label="Settings" title="Settings (Ctrl+,)" onClick={onSettings}>
          <Settings size={20} aria-hidden="true" />
        </button>
        <button className="top-icon" aria-label="Help" title="Help (F1)" onClick={onHelp}>
          <CircleHelp size={20} aria-hidden="true" />
        </button>
      </nav>
    </header>
  );
}
