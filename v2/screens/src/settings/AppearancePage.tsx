/**
 * Settings › Appearance (board SettingsAppearance): the theme with a small picture of each, what
 * Match the system follows now, the accent colour, marks on photos, the tool bar under the photos (CC-081) and
 * the text size. All of it
 * belongs to this device. Behind photos follows the theme (D-42), so there is no choice for it.
 */
import { useState } from "react";
import { resolveTheme, type ThemeChoice } from "../theme/useTheme";
import { useShowCheckedOut } from "../components/Thumb";
import { TOOL_BAR_KEY, useShowToolBar } from "../components/ToolBar";
import { ACCENTS, readAccent, readTextSize, saveAccent, saveShowCheckedOut, saveShowToolBar, saveTextSize, type Accent, type TextSize } from "./appearance";
import { Radios, Row, Section, SwitchLine } from "./parts";

const THEMES: [ThemeChoice, string, string][] = [
  ["system", "Match the system", "Follows your computer"],
  ["dark", "Dark", "The app's own look"],
  ["light", "Light", "For bright rooms"],
];

/** A tiny window: a bar and four photo tiles, in dark, light or half of each. */
function Preview({ look }: { look: ThemeChoice }) {
  const half = (side: "dark" | "light") => (
    <span className={`st-mini ${side}`}>
      <span className="st-mini-tile t1" />
      <span className="st-mini-tile t2" />
      <span className="st-mini-tile t3" />
      <span className="st-mini-tile t4" />
    </span>
  );
  return (
    <span className="st-preview" aria-hidden>
      {look === "system" ? (
        <>
          {half("dark")}
          {half("light")}
        </>
      ) : (
        <>
          {half(look)}
          {half(look)}
        </>
      )}
    </span>
  );
}

export function AppearancePage({ choice, onChoose, marks }: {
  choice: ThemeChoice;
  onChoose: (c: ThemeChoice) => void;
  marks?: { on: boolean; set: (on: boolean) => void };
}) {
  const [accent, setAccent] = useState<Accent>(readAccent);
  const [size, setSize] = useState<TextSize>(readTextSize);
  const showCheckedOut = useShowCheckedOut();
  const showToolBar = useShowToolBar();
  const now = resolveTheme("system");
  return (
    <div className="st-pad st-doc">
      <Section title="Theme" note="Dark is the app's own look. Match the system follows your computer and switches when it does, for example dark in the evening.">
        <div className="st-themes" role="radiogroup" aria-label="Theme">
          {THEMES.map(([v, label, why]) => (
            <label key={v} className={`st-theme${choice === v ? " on" : ""}`}>
              <Preview look={v} />
              <span className="st-theme-words">
                <input type="radio" name="theme" checked={choice === v} onChange={() => onChoose(v)} />
                <span>
                  <strong>{label}</strong>
                  <span className="st-note">{why}</span>
                </span>
              </span>
            </label>
          ))}
        </div>
        <p className="st-note">
          Your computer is set to {now} now{choice === "system" ? `, so the app is ${now}.` : "."}
        </p>
      </Section>
      <Section title="Accent colour" note="Used for buttons, selection and links. Each is tuned for dark and for light.">
        <div className="st-accents" role="radiogroup" aria-label="Accent colour">
          {ACCENTS.map((a) => (
            <button
              key={a.key}
              type="button"
              role="radio"
              aria-checked={accent === a.key}
              aria-label={a.name}
              title={a.name}
              className={`st-accent${accent === a.key ? " on" : ""}`}
              style={{ background: document.documentElement.dataset.theme === "light" ? a.light : a.dark }}
              onClick={() => {
                saveAccent(a.key);
                setAccent(a.key);
              }}
            />
          ))}
        </div>
      </Section>
      <Section title="Photo grid">
        <SwitchLine
          on={marks?.on ?? true}
          label="Show marks on photos (stars, labels, favourite)"
          onToggle={() => marks?.set(!(marks?.on ?? true))}
        />
        <SwitchLine
          on={showCheckedOut}
          label="Show a Checked out badge on photos out for editing"
          note="Photos you checked out from Export to edit in another app, until you check them back in."
          onToggle={() => saveShowCheckedOut(!showCheckedOut)}
        />
        <SwitchLine
          on={showToolBar}
          label="Show the tool bar under the photos"
          note={`Big buttons for Quick Fix, Rotate, Edit, Title, Tags, Dates and more, on the photos you chose. ${TOOL_BAR_KEY} shows or hides it too.`}
          onToggle={() => saveShowToolBar(!showToolBar)}
        />
        <Row label="Text size">
          <Radios<TextSize>
            name="text-size"
            label="Text size"
            value={size}
            options={[["normal", "Normal"], ["large", "Large"]]}
            onPick={(s) => {
              saveTextSize(s);
              setSize(s);
            }}
          />
        </Row>
      </Section>
    </div>
  );
}
