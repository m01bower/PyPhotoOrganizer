/**
 * Settings › General (Spec 7, Settings; Spec 3's general settings): how archive folders and file
 * names are made, Rotate the pixels, whose photos the archive keeps, and the two "Behaving like
 * today's app" album settings. Every value is the engine's (settings, archive), saved as changed.
 */
import { useState } from "react";
import { call } from "../api/client";
import type { ArchiveSettings, ArchiveSettingsChange, FilenameTemplate } from "../api/types";
import { PeopleWindow } from "../people/PeopleWindow";
import { usePeople } from "../people/people";
import { useNotices } from "../state/notices";
import { NAME_TEMPLATES } from "../utilities/panes";
import { ConverterHelp, converterWords, useVideoConverter } from "../components/VideoConverterHelp";
import { Radios, Row, SaveOnBlur, Section, SwitchLine, useSetting } from "./parts";

export const FOLDER_TEMPLATES: [string, string][] = [
  ["{YYYY}/{MM}/{DD}", "Year / month / day (2019/06/16)"],
  ["{YYYY}/{MM}-{month_sname}/{DD}", "Year / month and name / day (2019/06-Jun/16)"],
  ["{YYYY}/{MM}", "Year / month (2019/06)"],
  ["{YYYY}", "Year only (2019)"],
];

export function useArchiveSettings() {
  const s = useSetting<ArchiveSettings>(() => call("settings/get_archive_settings", {}), "Reading the settings");
  const change = (changes: ArchiveSettingsChange) => s.save(() => call("settings/update_archive_settings", { changes }));
  return { settings: s.value, change };
}

export function GeneralPage() {
  const { notify } = useNotices();
  const { settings, change } = useArchiveSettings();
  const names = useSetting<FilenameTemplate>(() => call("archive/get_filename_template", {}), "Reading the name template");
  const { people } = usePeople();
  const [peopleOpen, setPeopleOpen] = useState(false);
  const video = useVideoConverter();

  const folder = settings?.organization_template ?? "";
  const ownFolder = !!settings && !FOLDER_TEMPLATES.some(([t]) => t === folder);
  const name = names.value?.template ?? "";
  const ownName = !!names.value && !NAME_TEMPLATES.some((t) => t.template === name);
  return (
    <div className="st-pad st-doc">
      <Section title="Archive folders" note="Where each photo goes in the archive, by its date. A change applies to photos filed from now on.">
        <Radios<string>
          name="folders"
          label="Archive folders"
          value={ownFolder ? "own" : folder}
          options={[...FOLDER_TEMPLATES.map(([t, w]) => [t, w] as [string, string]), ["own", "Your own pattern"]]}
          onPick={(t) => (t === "own" ? notify("Type your own pattern below, such as {YYYY}/{MM}-{month_name}.") : void change({ organization_template: t }))}
        />
        <Row label="Pattern" note="{YYYY} year, {MM} month, {DD} day, {month_name} June, {month_sname} Jun, {day_name} Sunday.">
          <SaveOnBlur wide label="Folder pattern" value={folder} onSave={(t) => void change({ organization_template: t })} />
        </Row>
      </Section>
      <Section
        title="File names"
        note="Used while Date-based file names is on (Settings › Features). Files already in the archive keep their names until Utilities › Rename archive files runs."
      >
        <Radios<string>
          name="names"
          label="File names"
          value={ownName ? "own" : name}
          options={[...NAME_TEMPLATES.map((t) => [t.template, t.words] as [string, string]), ["own", "Your own pattern"]]}
          onPick={(t) =>
            t === "own" ? notify("Type your own pattern below, such as {year}{month}{day}_{original_name}.") : void names.save(() => call("archive/set_filename_template", { template: t }), "Changing the file names")
          }
        />
        <Row label="Pattern" note={names.value ? `Placeholders: ${names.value.placeholders.map((p) => `{${p}}`).join(" ")}` : undefined}>
          <SaveOnBlur wide label="File name pattern" value={name} onSave={(t) => void names.save(() => call("archive/set_filename_template", { template: t }), "Changing the file names")} />
        </Row>
      </Section>
      <Section title="Turning photos">
        <SwitchLine
          on={settings?.rotate_pixels ?? false}
          label="Turn the picture itself"
          note="When on, a quarter turn rewrites the picture losslessly instead of only setting its orientation flag, for apps that ignore the flag."
          onToggle={() => settings && void change({ rotate_pixels: !settings.rotate_pixels })}
        />
      </Section>
      <Section title="Videos" note="Newer iPhone videos (HEVC), AVI and WMV are converted while they play, by ffmpeg on this computer. Your video files are never changed.">
        <Row label="Video converter">
          <span data-state={video.converter?.state ?? "asking"}>{video.converter ? converterWords(video.converter) : "Checking…"}</span>
          <ConverterHelp converter={video.converter} onRecheck={() => void video.recheck()} />
        </Row>
      </Section>
      <Section title="People" note="Whose photos the archive keeps. Each import source says whose photos it holds, and filters can pick by person.">
        <Row label={people.map((p) => p.name).join(", ") || "Loading…"}>
          <button className="btn" onClick={() => setPeopleOpen(true)}>
            Change…
          </button>
        </Row>
      </Section>
      <Section title="Albums" note="Behaving like today's app: the earlier app's albums worked this way.">
        <SwitchLine
          on={settings?.new_album_export_default ?? false}
          label="New albums get export settings"
          note="Each new album starts with a copies folder, as in the earlier app."
          onToggle={() => settings && void change({ new_album_export_default: !settings.new_album_export_default })}
        />
        <Row label="Album copies" note="Live copies follow the album; a snapshot keeps what was copied until you refresh it.">
          <Radios<"live" | "snapshot">
            name="copies"
            label="Album copies"
            value={settings?.album_copies_mode ?? null}
            options={[["live", "Live"], ["snapshot", "Snapshot"]]}
            onPick={(m) => void change({ album_copies_mode: m })}
          />
        </Row>
      </Section>
      {peopleOpen && (
        <PeopleWindow onClose={() => setPeopleOpen(false)} />
      )}
    </div>
  );
}
