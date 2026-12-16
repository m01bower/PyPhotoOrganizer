import { describe, expect, it } from "vitest";
import { rateWords, tookWords } from "../words";

const at = (s: number) => new Date(Date.UTC(2026, 11, 16, 12, 0, s)).toISOString();

describe("import timing words", () => {
  it("gives seconds, then minutes and seconds, then hours", () => {
    expect(tookWords(at(0), at(48))).toBe("took 48 s");
    expect(tookWords(at(0), at(83))).toBe("took 1 min 23 s");
    expect(tookWords(at(0), at(3 * 3600 + 125))).toBe("took 3 h 2 min");
    expect(tookWords(at(0), null)).toBe("");
  });
  it("gives a files-a-second rate for comparing runs", () => {
    expect(rateWords(1270, at(0), at(254))).toBe("5.0 files a second");
    expect(rateWords(1270, at(0), at(100))).toBe("13 files a second");
    expect(rateWords(0, at(0), at(10))).toBe("");
  });
});
