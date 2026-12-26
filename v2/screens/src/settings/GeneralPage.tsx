/**
 * Settings › General (Spec 7, Settings; Spec 3's general settings): how archive folders and file
 * names are made, Rotate the pixels, whose photos the archive keeps, and the two "Behaving like
 * today's app" album settings. Every value is the engine's (settings, archive), saved as changed.
 */
import { useState, type ReactNode } from "react";
import { call } from "../api/client";
import type { ArchiveSettings, ArchiveSettingsChange, FilenameTemplate } from "../api/types";
import { PeopleWindow } from "../people/PeopleWindow";
import { usePeople } from "../people/people";
import { NAME_TEMPLATES } from "../utilities/panes";
import { ConverterHelp, converterWords, useVideoConverter } from "../components/VideoConverterHelp";
import { Radios, Row, SaveOnBlur, Section, SwitchLine, useSetting } from "./parts";
import { ARCHIVE_UNDO } from "./settingUndo";
import { VoiceTypingSection } from "../voice/VoiceSettings";

export const FOLDER_TEMPLATES: [string, string][] = [
  ["{YYYY}/{MM}/{DD}", "Year, month and day"],
  ["{YYYY}/{MM}-{month_sname}/{DD}", "Year, month with its name, and day"],
  ["{YYYY}/{MM}", "Year and month"],
  ["{YYYY}", "Year only"],
];

/** What the codes of "Your own pattern" stand for, in plain words with an example (a photo of 4 July 2018). */
export const OWN_PATTERN_NOTE =
  "Write / between folders. Each word in { } is swapped for part of the photo's date: {YYYY} the year (2018), {MM} the month as a number (07), " +
  "{DD} the day (04), {month_name} the month's name (July), {month_sname} its short name (Jul), {day_name} the day of the week (Wednesday), {day_sname} its short name (Wed). " +
  "For example, {YYYY}/{MM} puts a photo of 4 July 2018 in 2018 / 07. A part the photo's date does not have becomes 00: " +
  "a photo known only by its year goes in 2018 / 00, and one with no date in 0000 / 00.";

const two = (n: number) => String(n).padStart(2, "0");

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];

/** The folders a photo taken on `day` goes into: "2026 / 12 / 19". The same words the engine files under
 * (core.shared.folder_pattern): English names, placeholders in any case, / or \ between folders. */
export function folderExample(template: string, day: Date): string {
  const month = MONTHS[day.getMonth()];
  const weekday = DAYS[day.getDay()];
  const part: Record<string, string> = {
    yyyy: String(day.getFullYear()), year: String(day.getFullYear()),
    mm: two(day.getMonth() + 1), month: two(day.getMonth() + 1),
    dd: two(day.getDate()), day: two(day.getDate()),
    month_name: month, month_sname: month.slice(0, 3),
    day_name: weekday, day_sname: weekday.slice(0, 3),
  };
  return template
    .replace(/\{([^{}]*)\}/g, (all, k: string) => part[k.toLowerCase()] ?? all)
    .split(/[\\/]/)
    .map((f) => f.trim())
    .filter((f) => f)
    .join(" / ");
}

/** A photo's file name under one of the offered choices: "2026-12-19-154501.jpg". */
export function nameExample(template: string, at: Date): string {
  const part: Record<string, string> = {
    year: String(at.getFullYear()), month: two(at.getMonth() + 1), day: two(at.getDate()),
    hour: two(at.getHours()), minute: two(at.getMinutes()), second: two(at.getSeconds()), original_name: "IMG_4021",
  };
  return `${template.replace(/\{(\w+)\}/g, (all, k: string) => part[k] ?? all)}.jpg`;
}

/** A choice: what it is, and what it makes of a photo taken today. */
function Choice({ words, example }: { words: string; example: string }) {
  return (
    <span>
      {words} <span className="muted">· a photo taken now: </span>
      <strong className="st-example">{example}</strong>
    </span>
  );
}

export function useArchiveSettings() {
  const s = useSetting<ArchiveSettings>(() => call("settings/get_archive_settings", {}), "Reading the settings", ARCHIVE_UNDO);
  const change = (changes: ArchiveSettingsChange) => s.save(() => call("settings/update_archive_settings", { changes }));
  return { settings: s.value, change };
}

export function GeneralPage() {
  const { settings, change } = useArchiveSettings();
  const names = useSetting<FilenameTemplate>(() => call("archive/get_filename_template", {}), "Reading the name template");
  const { people } = usePeople();
  const [peopleOpen, setPeopleOpen] = useState(false);
  const video = useVideoConverter();

  const folder = settings?.organization_template ?? "";
  const ownFolder = !!settings && !FOLDER_TEMPLATES.some(([t]) => t === folder);
  /** The operator asked to write a pattern of their own; until then the pattern boxes stay out of sight. */
  const [writing, setWriting] = useState({ folder: false, name: false });
  const now = new Date();
  const name = names.value?.template ?? "";
  const ownName = !!names.value && !NAME_TEMPLATES.some((t) => t.template === name);
  return (
    <div className="st-pad st-doc">
      <Section title="Archive folders" note="Where each photo goes in the archive, by its date. A change applies to photos filed from now on.">
        <Radios<string>
          name="folders"
          label="Archive folders"
          value={ownFolder || writing.folder ? "own" : folder}
          options={[
            ...FOLDER_TEMPLATES.map(([t, w]) => [t, <Choice words={w} example={folderExample(t, now)} />] as [string, ReactNode]),
            ["own", ownFolder ? <Choice words="Your own pattern" example={folderExample(folder, now)} /> : "Your own pattern…"],
          ]}
          onPick={(t) => {
            setWriting((w) => ({ ...w, folder: t === "own" }));
            if (t !== "own") void change({ organization_template: t });
          }}
        />
        {(ownFolder || writing.folder) && (
          <Row label="Your own pattern" note={OWN_PATTERN_NOTE}>
            <SaveOnBlur wide label="Folder pattern" value={folder} onSave={(t) => void change({ organization_template: t })} />
          </Row>
        )}
      </Section>
      <Section
        title="File names"
        note="Used while Date-based file names is on (Settings › Features). Files already in the archive keep their names until Utilities › Rename archive files runs."
      >
        <Radios<string>
          name="names"
          label="File names"
          value={ownName || writing.name ? "own" : name}
          options={[
            ...NAME_TEMPLATES.map((t) => [t.template, <Choice words={t.words} example={nameExample(t.template, now)} />] as [string, ReactNode]),
            ["own", ownName ? "Your own pattern" : "Your own pattern…"],
          ]}
          onPick={(t) => {
            setWriting((w) => ({ ...w, name: t === "own" }));
            if (t !== "own") void names.save(() => call("archive/set_filename_template", { template: t }), "Changing the file names");
          }}
        />
        {(ownName || writing.name) && (
          <Row label="Your own pattern" note={names.value ? `The app fills in the parts in braces: ${names.value.placeholders.map((p) => `{${p}}`).join(" ")}` : undefined}>
            <SaveOnBlur wide label="File name pattern" value={name} onSave={(t) => void names.save(() => call("archive/set_filename_template", { template: t }), "Changing the file names")} />
          </Row>
        )}
      </Section>
      <Section title="Turning photos">
        <SwitchLine
          on={settings?.rotate_pixels ?? false}
          label="Turn the picture itself"
          note="Usually the app only notes in the file which way is up. Turn this on if another program still shows your photos on their side: the picture itself is turned, with no loss of quality."
          onToggle={() => settings && void change({ rotate_pixels: !settings.rotate_pixels })}
        />
      </Section>
      <Section title="Videos" note="Newer iPhone videos, AVI and WMV are converted while they play, by ffmpeg, a free video tool on this computer. Your video files are never changed.">
        <Row label="Video converter">
          <span data-state={video.converter?.state ?? "asking"}>{video.converter ? converterWords(video.converter) : "Checking…"}</span>
          <ConverterHelp converter={video.converter} onRecheck={() => void video.recheck()} />
        </Row>
      </Section>
      <Section title="Owners" note="Whose photos the archive keeps. Each import source says whose photos it holds, and filters can pick by owner.">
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
      <VoiceTypingSection />
      {peopleOpen && (
        <PeopleWindow onClose={() => setPeopleOpen(false)} />
      )}
    </div>
  );
}
