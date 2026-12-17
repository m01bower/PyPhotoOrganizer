/**
 * The menu bar (D-41): Import, Review, Albums, Settings, Help, and the search field (Ctrl+K).
 * It is the app's only menu bar; the desktop window has no menu of its own. Every item is always clickable; an item whose screen is not built yet says so.
 */
import { useState } from "react";
import { Check } from "lucide-react";
import { Popover } from "./Popover";

export interface MenuItem {
  label: string;
  keys?: string;
  run: () => void;
  checked?: boolean;
  heading?: boolean;
  /** A sub-menu, shown when pointed at. */
  children?: (MenuItem | "-")[];
}

export type Menus = Record<string, (MenuItem | "-")[]>;

interface Props {
  menus: Menus;
  onSearch: (text: string) => void;
}

export function MenuBar({ menus, onSearch }: Props) {
  const [open, setOpen] = useState<string | null>(null);
  const [text, setText] = useState("");
  return (
    <header className="menubar">
      <nav className="menus" aria-label="Menu bar">
        {Object.entries(menus).map(([name, items]) => (
          <div key={name} className="menu">
            <button
              className={`menu-btn${open === name ? " open" : ""}`}
              aria-haspopup="menu"
              aria-expanded={open === name}
              onClick={() => setOpen(open === name ? null : name)}
              onMouseEnter={() => open && open !== name && setOpen(name)}
            >
              {name}
            </button>
            {open === name && (
              <Popover onClose={() => setOpen(null)} className="menu-list" label={name}>
                <ul role="menu">
                  {items.map((it, i) => (
                    <Entry key={i} item={it} close={() => setOpen(null)} />
                  ))}
                </ul>
              </Popover>
            )}
          </div>
        ))}
      </nav>
      <form
        className="search"
        role="search"
        onSubmit={(e) => {
          e.preventDefault();
          onSearch(text);
        }}
      >
        <span aria-hidden="true">⌕</span>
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
    </header>
  );
}

function Entry({ item, close }: { item: MenuItem | "-"; close: () => void }) {
  if (item === "-") return <li className="sep" role="separator" />;
  if (item.heading) return <li className="menu-heading">{item.label}</li>;
  if (item.children) {
    return (
      <li className="has-sub">
        <button role="menuitem" aria-haspopup="menu" className="menu-item" onClick={item.run}>
          <span className="menu-check" />
          <span className="menu-label">{item.label}</span>
          <span className="menu-keys">›</span>
        </button>
        <ul className="submenu popover menu-list" role="menu">
          {item.children.map((c, i) => (
            <Entry key={i} item={c} close={close} />
          ))}
        </ul>
      </li>
    );
  }
  return (
    <li>
      <button
        role={item.checked === undefined ? "menuitem" : "menuitemcheckbox"}
        aria-checked={item.checked}
        className="menu-item"
        onClick={() => {
          close();
          item.run();
        }}
      >
        <span className="menu-check">{item.checked ? <Check size={13} aria-hidden="true" /> : null}</span>
        <span className="menu-label">{item.label}</span>
        {item.keys && <span className="menu-keys">{item.keys}</span>}
      </button>
    </li>
  );
}
