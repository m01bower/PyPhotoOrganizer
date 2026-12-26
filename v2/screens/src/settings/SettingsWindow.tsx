/**
 * The Settings window (Spec 7, Settings; boards SettingsAppearance, SettingsFeatures, SettingsMap):
 * the Settings menu or Ctrl+, with its pages down the left. Changes are saved as they are made;
 * there is no OK button. Help opens the page about the page shown (F1 does the same).
 */
import { CircleHelp, Settings as SettingsIcon } from "lucide-react";
import { useEffect, useState } from "react";
import type { ThemeChoice } from "../theme/useTheme";
import { AppearancePage } from "./AppearancePage";
import { ArchiveDisks } from "./ArchiveDisks";
import { FeaturesPage } from "./FeaturesPage";
import { GeneralPage } from "./GeneralPage";
import { HolidaysPage } from "./HolidaysPage";
import { useHolidaysOn } from "./holidaysFeature";
import { ImportPage } from "./ImportPage";
import { capture } from "./keyBindings";
import { KeysPage } from "./KeysPage";
import { AccountsPage, AdvancedPage, MapPage } from "./MorePages";
import { BackupPage } from "./BackupPage";
import "./settings.css";
import { BackToPhotos } from "../components/BackToPhotos";
import { CloseButton } from "../components/CloseButton";

export type SettingsPage =
  | "general" | "appearance" | "disks" | "import" | "map" | "holidays" | "features" | "keys" | "accounts" | "backup" | "advanced";

/** The pages, in order, down the left of the Settings window (the top bar's gear opens it). */
export const SETTINGS_PAGES: { key: SettingsPage; label: string }[] = [
  { key: "general", label: "General" },
  { key: "appearance", label: "Appearance" },
  { key: "disks", label: "Archive and disks" },
  { key: "import", label: "Import" },
  { key: "map", label: "Map storage" },
  { key: "holidays", label: "Holidays" },
  { key: "features", label: "Features" },
  { key: "keys", label: "Keys" },
  { key: "accounts", label: "Accounts" },
  { key: "backup", label: "Backup" },
  { key: "advanced", label: "Advanced" },
];

/** The pages shown: Holidays only while the Holidays feature is on. */
export function visiblePages(holidaysOn: boolean): { key: SettingsPage; label: string }[] {
  return SETTINGS_PAGES.filter((p) => p.key !== "holidays" || holidaysOn);
}

interface Props {
  page: SettingsPage;
  onPage: (p: SettingsPage) => void;
  theme: { choice: ThemeChoice; setChoice: (c: ThemeChoice) => void };
  /** Photo Review's marks on photos, which Appearance turns on and off. */
  marks?: { on: boolean; set: (on: boolean) => void };
  /** People…: who the archive keeps photos for (its own window). */
  onPeople?: () => void;
  onClose: () => void;
}

export function SettingsWindow({ page, onPage, theme, marks, onPeople, onClose }: Props) {
  const holidaysOn = useHolidaysOn();
  // Opened from the Filter window ("Edit holiday calendar…"): shown over it, and Esc comes back to it.
  const [over] = useState(() => !!document.querySelector(".filter-window"));
  useEffect(() => {
    // Settings is on the top layer: only what is drawn in it, or opened over it (People), takes Esc first.
    const blocking = ".st-window .modal-back, .st-window .pp-window, .modal-back.over-top";
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !capture.on && !document.querySelector(blocking)) {
        e.stopPropagation();
        onClose();
      }
    };
    window.addEventListener("keydown", key, true);
    return () => window.removeEventListener("keydown", key, true);
  }, [onClose]);

  return (
    <div className={`st-window${over ? " st-over" : ""}`} role="dialog" aria-label="Settings">
      <header className="st-head">
        <BackToPhotos onBack={onClose} escHint />
        <strong className="st-title-words">
          <SettingsIcon size={15} aria-hidden /> Settings
        </strong>
        <span className="muted">saved as you change them</span>
        <span className="spacer" />
        <button className="btn ghost st-icon-btn head-btn" onClick={() => window.dispatchEvent(new KeyboardEvent("keydown", { key: "F1", bubbles: true }))}>
          <CircleHelp size={20} aria-hidden /> Help
        </button>
        <CloseButton onClose={onClose} label="Close Settings" />
      </header>
      <div className="st-body">
        <nav className="st-nav" aria-label="Settings pages">
          {visiblePages(holidaysOn).map((p) => (
            <button key={p.key} className={`st-nav-item${page === p.key ? " on" : ""}`} aria-current={page === p.key ? "page" : undefined} onClick={() => onPage(p.key)}>
              {p.label}
            </button>
          ))}
          {onPeople && (
            <button className="st-nav-item st-nav-people" onClick={onPeople}>
              Owners…
            </button>
          )}
        </nav>
        <main className="st-page">
          {page === "disks" ? (
            <ArchiveDisks />
          ) : page === "appearance" ? (
            <AppearancePage choice={theme.choice} onChoose={theme.setChoice} marks={marks} />
          ) : page === "general" ? (
            <GeneralPage />
          ) : page === "import" ? (
            <ImportPage />
          ) : page === "map" ? (
            <MapPage />
          ) : page === "holidays" ? (
            <HolidaysPage onFeatures={() => onPage("features")} />
          ) : page === "features" ? (
            <FeaturesPage />
          ) : page === "keys" ? (
            <KeysPage />
          ) : page === "accounts" ? (
            <AccountsPage onPage={onPage} />
          ) : page === "backup" ? (
            <BackupPage />
          ) : (
            <AdvancedPage />
          )}
        </main>
      </div>
    </div>
  );
}
