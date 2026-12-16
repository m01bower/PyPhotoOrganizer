/**
 * The Settings window (Spec 7, Settings): File › Settings… or Ctrl+, with its pages down the left.
 * Changes are saved as they are made; there is no OK button. Pages not built yet say so when
 * clicked (controls are never greyed out).
 */
import { useEffect } from "react";
import type { ThemeChoice } from "../theme/useTheme";
import { ArchiveDisks } from "./ArchiveDisks";
import "./settings.css";
import { BackToPhotos } from "../components/BackToPhotos";

export type SettingsPage =
  | "general" | "appearance" | "disks" | "import" | "map" | "features" | "keys" | "accounts" | "backup" | "advanced";

/** The pages, in order; Photo Review's Settings menu opens each one (D-41). */
export const SETTINGS_PAGES: { key: SettingsPage; label: string }[] = [
  { key: "general", label: "General" },
  { key: "appearance", label: "Appearance" },
  { key: "disks", label: "Archive and disks" },
  { key: "import", label: "Import" },
  { key: "map", label: "Map storage" },
  { key: "features", label: "Features" },
  { key: "keys", label: "Keys" },
  { key: "accounts", label: "Accounts" },
  { key: "backup", label: "Backup" },
  { key: "advanced", label: "Advanced" },
];

interface Props {
  page: SettingsPage;
  onPage: (p: SettingsPage) => void;
  theme: { choice: ThemeChoice; setChoice: (c: ThemeChoice) => void };
  onClose: () => void;
}

export function SettingsWindow({ page, onPage, theme, onClose }: Props) {
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !document.querySelector(".modal-back")) {
        e.stopPropagation();
        onClose();
      }
    };
    window.addEventListener("keydown", key, true);
    return () => window.removeEventListener("keydown", key, true);
  }, [onClose]);

  const label = SETTINGS_PAGES.find((p) => p.key === page)?.label ?? "";
  return (
    <div className="st-window" role="dialog" aria-label="Settings">
      <header className="st-head">
        <BackToPhotos onBack={onClose} escHint />
        <strong>⚙ Settings</strong>
        <span className="spacer" />
        <button className="btn ghost" aria-label="Close Settings" onClick={onClose}>
          ×
        </button>
      </header>
      <div className="st-body">
        <nav className="st-nav" aria-label="Settings pages">
          {SETTINGS_PAGES.map((p) => (
            <button key={p.key} className={`st-nav-item${page === p.key ? " on" : ""}`} aria-current={page === p.key ? "page" : undefined} onClick={() => onPage(p.key)}>
              {p.label}
            </button>
          ))}
        </nav>
        <main className="st-page">
          {page === "disks" ? (
            <ArchiveDisks />
          ) : page === "appearance" ? (
            <Appearance choice={theme.choice} onChoose={theme.setChoice} />
          ) : (
            <div className="st-pad">
              <h2>{label}</h2>
              <p className="muted">This page is not built yet. Its settings keep their defaults for now.</p>
            </div>
          )}
        </main>
      </div>
    </div>
  );
}

function Appearance({ choice, onChoose }: { choice: ThemeChoice; onChoose: (c: ThemeChoice) => void }) {
  const options: [ThemeChoice, string, string][] = [
    ["system", "Match the system", "Follows this computer's light or dark setting"],
    ["dark", "Dark", "The app's own look"],
    ["light", "Light", "A full light theme"],
  ];
  return (
    <div className="st-pad">
      <h2>Appearance</h2>
      <div className="muted small">Saved as you change it, on this device only.</div>
      <div className="answers st-narrow" role="radiogroup" aria-label="Theme">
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
    </div>
  );
}
