/**
 * Dates found, in plain words. The engine names a date after the field it was read from ("EXIF (complete
 * camera)", "XMP CreateDate"), which says nothing to most people; those names stay in All file information. The
 * same goes for the Date Score, a number out of 100: people are told how sure the app is instead.
 */

import type { DateSource, TakenDate } from "./types";

const WORDS: [RegExp, string][] = [
  [/^EXIF \(complete camera\)/i, "Saved by the camera"],
  [/^EXIF \(complete, set by tool\)/i, "Saved in the photo by a program"],
  [/^EXIF Taken \(midnight\)/i, "Saved in the photo, with no time of day"],
  [/^EXIF Taken \(partial\)/i, "Saved in the photo, but its other dates differ"],
  [/^EXIF Digitized/i, "When the photo was put on a computer"],
  [/^EXIF Taken/i, "Saved in the photo"],
  [/^Scanner date/i, "Saved by the scanner"],
  [/^Typed date in EXIF/i, "Typed into the photo"],
  [/^IPTC /i, "Written in the photo by a program"],
  [/^XMP DateTimeOriginal/i, "Date taken, written by a program"],
  [/^XMP /i, "Written in the photo by a program"],
  [/^Sidecar /i, "From the notes file beside the photo"],
  [/^Date from a copy beside the original/i, "From a copy beside the photo"],
  [/^Google Takeout date/i, "From Google Photos"],
  [/^Video date/i, "Saved in the video"],
  [/^GPS date/i, "From the GPS clock"],
  [/^Date in the file name/i, "In the file's name"],
  [/^Year and month in the file name/i, "Year and month in the file's name"],
  [/^File (modified )?date/i, "When the file was last saved"],
];

/** Where a date came from: the engine's label in plain words; a label already plain stays as it is. */
export function dateSourceWords(label: string): string {
  const plain = WORDS.find(([re]) => re.test(label))?.[1] ?? label.replace(/\s*\(UTC\)/, "");
  return /\(typed, before/i.test(label) && !/typed/i.test(plain) ? `${plain}, typed by someone` : plain;
}

const CAME_FROM: Record<DateSource, string> = {
  camera: "Saved by the camera",
  iptc: "Written in the photo by a program",
  xmp: "Written in the photo by a program",
  video: "Saved in the video",
  gps: "From the GPS clock",
  sidecar: "From the notes file beside the photo",
  filename: "From the file's name",
  folder: "From the folder's name",
  neighbours: "From the photos taken around it",
  os: "From when the file was last saved",
  operator: "You gave this date",
};

/** Where the photo's own date came from, under the date in the details panel. */
export function cameFromWords(t: TakenDate): string {
  return CAME_FROM[t.source] ?? "Found in the photo";
}

/** How sure the app is of a date, from its Date Score (the engine's own steps: 90 is accepted alone, under 30 is
 * no idea; core/dates/_weights.py). */
export function sureWords(score: number): string {
  if (score >= 90) return "Sure";
  if (score >= 70) return "Fairly sure";
  if (score >= 30) return "Not sure";
  return "Only a guess";
}
