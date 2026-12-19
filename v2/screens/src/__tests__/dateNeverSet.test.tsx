import { describe, expect, it } from "vitest";
import { ISSUE_WORDS, standInLine } from "../api/filters";
import { FLAG_WORDS } from "../review/words";

const row = (over: Partial<{ value: string; precision: string; family: string; role: string; note: string | null }>) => ({
  value: "2005-01-01T00:01:00",
  precision: "time",
  family: "camera",
  role: "ignored",
  note: "1 January 2005 with nothing else from the camera: treated as an unknown date",
  ...over,
});

describe("Date/time never set (CC-081)", () => {
  it("is the label everywhere", () => {
    expect(ISSUE_WORDS.unset_clock).toBe("Date/time never set");
    expect(FLAG_WORDS.unset_clock).toBe("Date/time never set");
  });

  it("explains it with the photo's own stand-in date and time", () => {
    expect(standInLine([row({})])).toBe("The camera wrote 1 January 2005, 00:01 — a stand-in, not the real date.");
    expect(standInLine([row({ value: "2008-01-01", precision: "day" })])).toBe("The camera wrote 1 January 2008 — a stand-in, not the real date.");
    expect(standInLine([row({ family: "filename", value: "1900-01-01T00:00:00", note: "1 January 1900 in the file name: a stand-in, treated as an unknown date" })])).toBe(
      "The file name says 1 January 1900, 00:00 — a stand-in, not the real date.",
    );
    expect(standInLine([row({ family: "gps", value: "1970-01-01", precision: "day", note: "GPS clock at zero (1970-01-01)" })])).toBe(
      "The GPS wrote 1 January 1970 — a stand-in, not the real date.",
    );
  });

  it("says nothing when no stand-in date was found", () => {
    expect(standInLine([row({ role: "candidate", note: null })])).toBeNull();
    expect(standInLine(undefined)).toBeNull();
  });
});
