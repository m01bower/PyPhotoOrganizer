/**
 * Keyboard shortcuts (press ?; board HelpKeys): every key by task in columns, with the keys the
 * operator changed in Settings › Keys (settings.get_key_bindings, CC-013) shown in their place.
 * Help opens Help's Keys page; Esc or Back to photos closes it.
 */
import { CircleHelp, Keyboard } from "lucide-react";
import { useEffect, useState } from "react";
import { call } from "../api/client";
import { BackToPhotos } from "../components/BackToPhotos";
import { keyGroupsFor } from "./keys";
import { useFeatures } from "../settings/holidaysFeature";
import "./help.css";
import { CloseButton } from "../components/CloseButton";

export function KeysWindow({ onClose }: { onClose: () => void }) {
  const on = useFeatures();
  const [custom, setCustom] = useState<Record<string, string>>({});
  useEffect(() => {
    call("settings/get_key_bindings", {})
      .then(setCustom)
      .catch(() => undefined); // an engine without changed keys shows the standard ones
  }, []);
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
    <div className="kw-window" role="dialog" aria-label="Keyboard shortcuts" aria-modal="true">
      <header className="kw-head">
        <BackToPhotos onBack={onClose} escHint />
        <strong className="kw-title">
          <Keyboard size={16} aria-hidden /> Keyboard shortcuts
        </strong>
        <span className="muted">press ? anywhere to see this list · every key can be changed in Settings › Keys</span>
        <span className="spacer" />
        <button
          className="btn ghost kw-icon head-btn"
          onClick={() => window.dispatchEvent(new KeyboardEvent("keydown", { key: "F1", bubbles: true }))}
        >
          <CircleHelp size={20} aria-hidden /> Help
        </button>
        <CloseButton onClose={onClose} />
      </header>
      <div className="kw-body">
        {keyGroupsFor(on).map((g) => (
          <section key={g.group} className="kw-group" aria-label={g.group}>
            <h3>{g.group}</h3>
            <table className="kw-table">
              <tbody>
                {g.items.map((i) => {
                  const mine = i.id ? custom[i.id] : undefined;
                  return (
                    <tr key={i.keys}>
                      <td>
                        <span className="kbd big">{mine ?? i.keys}</span>
                      </td>
                      <td>
                        {i.words}
                        {mine && <span className="muted"> (you changed it from {i.keys})</span>}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </section>
        ))}
      </div>
    </div>
  );
}
