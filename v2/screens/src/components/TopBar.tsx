/**
 * The top bar (operator's decision, 2026-12-17, which replaces D-41's menu bar): plain tabs that
 * each take you to one place, with no drop-down menus, as in Picasa.
 * - left: Photos (the photo grid), Albums (the album screen), Import (the Import screen);
 * - the search field (Ctrl+K);
 * - the status line: what just happened, in one slim line in the space kept for it (state/notices.tsx);
 * - far right: Utilities, Undo (the newest change; Ctrl+Z), a gear for Settings and ? for Help.
 * Everything else is where you use it: right-click on a photo, the selection bar, the sidebar and
 * the keys (see TOP_BAR_HOMES in PhotoReview.tsx). The tab whose place is open is shown as chosen.
 */
import { useState } from "react";
import { Album, CircleHelp, Download, Images, Search, Settings, Wrench } from "lucide-react";
import { StatusSlot, UndoButton } from "../state/notices";

export type Place = "photos" | "albums" | "import" | "utilities";

interface Props {
  active: Place | null;
  onPlace: (p: Place) => void;
  onSettings: () => void;
  onHelp: () => void;
  onSearch: (text: string) => void;
}

const LEFT: { key: Place; label: string; icon: typeof Images }[] = [
  { key: "photos", label: "Photos", icon: Images },
  { key: "albums", label: "Albums", icon: Album },
  { key: "import", label: "Import", icon: Download },
];

export function TopBar({ active, onPlace, onSettings, onHelp, onSearch }: Props) {
  const [text, setText] = useState("");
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
          onSearch(text);
        }}
      >
        <Search size={14} aria-hidden="true" className="muted" />
        <input
          id="search-box"
          placeholder="Search photos, tags, albums and folders"
          aria-label="Search photos, tags, albums and folders"
          value={text}
          onChange={(e) => setText(e.target.value)}
          onKeyDown={(e) => e.stopPropagation()}
        />
        <span className="kbd">Ctrl+K</span>
      </form>
      <StatusSlot />
      <nav className="top-tabs top-right" aria-label="Tools">
        {tab("utilities", "Utilities", Wrench)}
        <UndoButton />
        <button className="top-icon" aria-label="Settings" title="Settings (Ctrl+,)" onClick={onSettings}>
          <Settings size={15} aria-hidden="true" />
        </button>
        <button className="top-icon" aria-label="Help" title="Help (F1)" onClick={onHelp}>
          <CircleHelp size={15} aria-hidden="true" />
        </button>
      </nav>
    </header>
  );
}
