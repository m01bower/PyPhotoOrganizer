/** CC-063: a date the scorer ignored says why in the Dates list, never its value. */
import { describe, expect, it } from "vitest";
import type { DateFound } from "../api/types";
import { foundDateWords } from "./DetailsPanel";

const row = (extra: Partial<DateFound>): DateFound => ({
  value: "1999-01-01T00:00:00", precision: "time", family: "camera", label: "EXIF Taken (midnight)",
  role: "candidate", points: null, is_conflict: false, note: null, ...extra,
});

describe("Details: dates found", () => {
  it("shows a 1 January placeholder as an unknown date, in plain words", () => {
    const note = "1 January 1999 with nothing else from the camera: treated as an unknown date";
    expect(foundDateWords(row({ role: "ignored", note }))).toBe(note);
  });

  it("shows a date that counts as its date", () => {
    expect(foundDateWords(row({ role: "candidate" }))).not.toContain("unknown");
    expect(foundDateWords(row({ role: "candidate" }))).toContain("1999");
  });
});
