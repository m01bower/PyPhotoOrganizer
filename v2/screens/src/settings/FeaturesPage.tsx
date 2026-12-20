/**
 * Settings › Features (board SettingsFeatures): one switch per optional feature
 * (settings.get_features / set_feature). Turning one off hides it everywhere and stops its
 * background work; nothing is deleted. People shows "Coming later".
 */
import { call } from "../api/client";
import type { Feature, FeatureInfo } from "../api/types";
import { useNotices } from "../state/notices";
import { Page, SwitchLine, useSetting } from "./parts";

export const FEATURE_WORDS: Record<Feature, string> = {
  review_before_archive: "New photos wait until you approve them; only then do they go into the archive. You can still choose it for each source in the Import window.",
  date_names: "Archive files are named from their approved date and time, such as 2019-06-16-184207.jpg.",
  similar_photos: "Groups bursts and near-copies into stacks, and finds similar shots when an import waits for your approval (Wait for my approval).",
  map_places: "The map, place names, location filters and location review.",
  holidays: "Holiday names in filters and groupings, such as Christmas or Easter.",
  ratings_labels: "Stars and colour labels on photos, and the filters that use them.",
  tags: "Tags on photos, the tag tree and tag filters.",
  underwater_fix: "Colour and distance correction for photos taken under water.",
  write_into_files:
    "Dates, places, tags, albums and turns are written into the photo files and the notes files beside them, so other apps see them. A turned HEIC photo is the exception: its turn shows in this app and in exported copies, but other apps showing the original file will not see it.",
  google_photos_export: "Albums can be copied to Google Photos and kept up to date.",
};

export function FeaturesPage() {
  const { notify } = useNotices();
  const { value: features, save } = useSetting<FeatureInfo[]>(() => call("settings/get_features", {}), "Reading the features");
  const flip = async (f: FeatureInfo) => {
    const ok = await save(() => call("settings/set_feature", { feature: f.feature, on: !f.on }), `Turning ${f.name} ${f.on ? "off" : "on"}`);
    if (ok) notify(`${f.name} is ${f.on ? "off: it is hidden everywhere, and nothing was deleted" : "on"}.`, "done", undefined, { key: `feature.${f.feature}` });
  };
  return (
    <Page
      title="Features"
      note="One switch per optional feature. Turning one off hides it everywhere (menus, sidebar, filters, badges, utilities) and stops its background work. Nothing is deleted; turning it back on brings it all back."
    >
      {features === null ? (
        <p className="muted">Loading…</p>
      ) : (
        <div className="st-list">
          {features.map((f) => (
            <SwitchLine
              key={f.feature}
              on={f.on}
              label={f.name}
              note={
                <>
                  {FEATURE_WORDS[f.feature]}
                  {f.note && <span className="st-accent-note">{f.note}.</span>}
                </>
              }
              onToggle={() => void flip(f)}
            />
          ))}
          <div className="switch-row st-switch">
            <button className="btn" onClick={() => notify("Finding and naming faces is planned for a later version.")}>
              Coming later
            </button>
            <span className="switch-text">
              <span className="switch-label">People</span>
              <span className="muted small">
                Finding and naming faces.
                <span className="st-accent-note">Planned for a later version.</span>
              </span>
            </span>
          </div>
        </div>
      )}
    </Page>
  );
}
