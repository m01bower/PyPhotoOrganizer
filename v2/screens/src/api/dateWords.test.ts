import { describe, expect, it } from "vitest";
import { dateSourceWords, sureWords } from "./dateWords";

describe("dates found, in plain words", () => {
  it("uses no field names", () => {
    // every label core/dates/_evidence.py gives
    const labels = ["EXIF (complete camera)", "EXIF (complete, set by tool)", "EXIF Taken (midnight)", "EXIF Taken (lone)", "EXIF Digitized (lone)", "EXIF Digitized (differs)", "EXIF Taken (partial)", "Scanner date (EXIF Taken)", "Typed date in EXIF", "IPTC Date Created", "XMP CreateDate", "XMP DateTimeOriginal", "XMP DateCreated (typed, before 1995)", "Sidecar CreateDate", "Video date (local and UTC agree)", "Video date (UTC)", "GPS date (UTC)", "Google Takeout date (UTC)", "Date in the file name (Unix time, UTC)", "Date from a copy beside the original (a_display.jpeg)"];
    for (const l of labels) expect(dateSourceWords(l), l).not.toMatch(/EXIF|XMP|IPTC|UTC|Sidecar|CreateDate|Digiti|Unix|lone|partial/i);
    expect(dateSourceWords("EXIF (complete camera)")).toBe("Saved by the camera");
  });
  it("leaves plain ones alone", () => {
    expect(dateSourceWords("Folder name")).toBe("Folder name");
    expect(dateSourceWords("Suggested")).toBe("Suggested");
  });
  it("says how sure the app is", () => {
    expect([95, 90, 70, 35, 10].map(sureWords)).toEqual(["Sure", "Sure", "Fairly sure", "Not sure", "Only a guess"]);
  });
});
