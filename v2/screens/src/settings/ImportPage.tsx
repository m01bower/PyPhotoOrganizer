/**
 * Settings › Import (Spec 3's import settings): which files are imported and with what companion
 * files, folders skipped, the import speed, the photo filter that keeps out icons and thumbnails,
 * finding similar shots at import, and the spot check of approved photos. Each value is its owner's
 * (imports, copies, similar, review), saved as it is changed.
 */
import { shownSkipped, withHiddenSkipped } from "../import/skippedFolders";
import { call } from "../api/client";
import type { ImportSettings, ImportSpeed, PhotoFilterChanges, PhotoFilterSettings, SimilarSettings } from "../api/types";
import { listWords, parseList, Radios, Row, SaveOnBlur, Section, SwitchLine, useSetting } from "./parts";
import { HowAlikeSlider } from "../similar/HowAlike";
import "../similar/similar.css";
import { IMPORT_UNDO, PHOTO_FILTER_UNDO, SIMILAR_UNDO, SPOT_UNDO } from "./settingUndo";

const SPEEDS: [ImportSpeed, string][] = [
  ["background", "In the background (slow, the computer stays quick)"],
  ["normal", "Normal"],
  ["full", "Full speed (uses the whole computer)"],
];

export function ImportPage() {
  const imp = useSetting<ImportSettings>(() => call("imports/get_import_settings", {}), "Reading the import settings", IMPORT_UNDO);
  const filter = useSetting<PhotoFilterSettings>(() => call("copies/get_photo_filter_settings", {}), "Reading the photo filter", PHOTO_FILTER_UNDO);
  const similar = useSetting<SimilarSettings>(() => call("similar/get_similar_settings", {}), "Reading the similar-photo settings", SIMILAR_UNDO);
  const spot = useSetting<number>(() => call("review/get_spot_check_rate", {}), "Reading the spot check", SPOT_UNDO);
  const s = imp.value;
  const setList = (key: keyof ImportSettings, fn: "imports/set_file_endings" | "imports/set_sidecar_extensions" | "imports/set_skipped_folder_names", text: string) =>
    void imp.save(async () => {
      const arg = fn === "imports/set_skipped_folder_names" ? { names: withHiddenSkipped(parseList(text), s?.skipped_folder_names ?? []) } : { endings: parseList(text) };
      const got = (await call(fn, arg as never)) as string[];
      return { ...(s as ImportSettings), [key]: got };
    }, "Saving the import setting");
  const f = filter.value;
  const setFilter = (changes: PhotoFilterChanges) => void filter.save(() => call("copies/update_photo_filter_settings", { changes }), "Saving the photo filter");
  const num = (v: string) => Math.max(0, Math.round(Number(v) || 0));
  return (
    <div className="st-pad st-doc">
      <Section title="What is imported" note="Files with these endings are imported; companion files with these endings travel with their photo.">
        <Row label="Photo and video files">
          <SaveOnBlur wide label="Photo and video file endings" value={s ? listWords(s.file_endings) : ""} onSave={(t) => setList("file_endings", "imports/set_file_endings", t)} />
        </Row>
        <Row label="Companion files" note="Small files that other programs keep beside a photo, such as .xmp and .aae.">
          <SaveOnBlur wide label="Companion file endings" value={s ? listWords(s.sidecar_extensions) : ""} onSave={(t) => setList("sidecar_extensions", "imports/set_sidecar_extensions", t)} />
        </Row>
        <Row label="Folders skipped" note="Folders with these names are never looked in. * matches any letters.">
          <SaveOnBlur wide label="Folders skipped" value={s ? listWords(shownSkipped(s.skipped_folder_names)) : ""} onSave={(t) => setList("skipped_folder_names", "imports/set_skipped_folder_names", t)} />
        </Row>
      </Section>
      <Section title="Import speed" note="Run overnight is chosen in the Import window.">
        <Radios<ImportSpeed>
          name="speed"
          label="Import speed"
          value={s?.import_speed ?? null}
          options={SPEEDS}
          onPick={(speed) =>
            void imp.save(async () => ({ ...(s as ImportSettings), import_speed: await call("imports/set_import_speed", { speed }) }), "Saving the import speed")
          }
        />
      </Section>
      <Section title="Photo filter" note="Keeps icons, thumbnails and web graphics out of the archive. Videos are never filtered.">
        <SwitchLine on={f?.enabled ?? true} label="Leave out small pictures" onToggle={() => f && setFilter({ enabled: !f.enabled })} />
        <Row label="Smallest file (KB)" note="Smaller files are empty or broken, so they are left out.">
          <SaveOnBlur type="number" label="Smallest file in KB" value={f ? String(Math.round(f.min_file_size / 1024)) : ""} onSave={(v) => setFilter({ min_file_size: num(v) * 1024 })} />
        </Row>
        <Row label="Leave out pictures smaller than" note="Pixels along the picture's long side, so a tall and a wide picture are treated alike. Smaller ones are thumbnails and icons.">
          <span className="st-pair">
            <SaveOnBlur type="number" label="Leave out pictures smaller than" value={f ? String(f.min_long_side) : ""} onSave={(v) => setFilter({ min_long_side: num(v) })} />
            pixels
          </span>
        </Row>
        <Row label="Ask about pictures smaller than" note="Pixels along the long side. These are imported, and Needs review › Small pictures asks whether to keep each one or delete it.">
          <span className="st-pair">
            <SaveOnBlur type="number" label="Ask about pictures smaller than" value={f ? String(f.ask_long_side) : ""} onSave={(v) => setFilter({ ask_long_side: num(v) })} />
            pixels
          </span>
        </Row>
        <Row label="Squares smaller than (pixels)" note="Small square pictures are usually icons.">
          <SaveOnBlur type="number" label="Smallest square" value={f ? String(f.smallest_square) : ""} onSave={(v) => setFilter({ smallest_square: num(v) })} />
        </Row>
        <Row label="Names left out" note="Files whose names contain these words, such as icon or thumb.">
          <SaveOnBlur wide label="Names left out" value={f ? listWords(f.excluded_name_patterns) : ""} onSave={(t) => setFilter({ excluded_name_patterns: parseList(t) })} />
        </Row>
        <SwitchLine
          on={f?.camera_overrides_size ?? true}
          label="A camera's photo is always imported"
          note="A photo with a camera make or model is kept even when it is small, and is not asked about."
          onToggle={() => f && setFilter({ camera_overrides_size: !f.camera_overrides_size })}
        />
        <SwitchLine on={f?.require_exif ?? false} label="Only photos with camera details" onToggle={() => f && setFilter({ require_exif: !f.require_exif })} />
      </Section>
      <Section title="Similar shots" note="Bursts and near-copies are grouped into stacks so you can keep the best (needs Similar photos in Features).">
        <SwitchLine
          on={similar.value?.on_import ?? true}
          label="Find similar photos after each import"
          onToggle={() => similar.value && void similar.save(() => call("similar/update_similar_settings", { changes: { on_import: !similar.value?.on_import } }))}
        />
        <Row label="Shots taken within">
          <Radios<2 | 10 | 60 | 120 | 600>
            name="similar-window"
            label="Shots taken within"
            value={similar.value?.time_window_seconds ?? null}
            options={[[2, "2 seconds"], [10, "10 seconds"], [60, "1 minute"], [120, "2 minutes (standard)"], [600, "10 minutes"]]}
            onPick={(w) => void similar.save(() => call("similar/update_similar_settings", { changes: { time_window_seconds: w } }))}
          />
        </Row>
        <Row label="How alike" note="Which shots go together in a stack: only near copies, or shots that are more loosely alike.">
          <HowAlikeSlider
            bits={similar.value ? similar.value.threshold_bits : null}
            onPick={(bits) => void similar.save(() => call("similar/update_similar_settings", { changes: { threshold_bits: bits } }))}
          />
        </Row>
      </Section>
      <Section title="Spot check" note="One approved photo in this many is shown again in Needs review, to catch dates approved by mistake. 0 turns it off.">
        <Row label="One in">
          <SaveOnBlur type="number" label="Spot check one in" value={spot.value === null ? "" : String(spot.value)} onSave={(v) => void spot.save(() => call("review/set_spot_check_rate", { rate: num(v) }))} />
        </Row>
      </Section>
    </div>
  );
}
