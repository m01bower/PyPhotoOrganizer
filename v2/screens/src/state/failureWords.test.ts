import { describe, expect, it } from "vitest";
import { failedWords, reasonsWords } from "./failureWords";

const f = (...reasons: string[]) => reasons.map((reason, i) => ({ id: i + 1, code: "EXTERNAL_FAILED", reason }));

describe("failure words", () => {
  it("one reason is said once, with Both or All N when every one failed", () => {
    expect(failedWords(f("no room", "no room"), "moved", 2)).toBe(" Both could not be moved: no room.");
    expect(failedWords(f(...Array(5).fill("no room")), "moved", 5)).toBe(" All 5 could not be moved: no room.");
    expect(failedWords(f("no room", "no room"), "moved", 9)).toBe(" 2 could not be moved: no room.");
    expect(failedWords(f("no room"), "moved", 1)).toBe(" 1 could not be moved: no room.");
    expect(failedWords([], "moved", 3)).toBe("");
  });

  it("different reasons are listed with their counts, up to three, never “(and others)”", () => {
    expect(failedWords(f("a", "b", "a"), "moved", 3)).toBe(" All 3 could not be moved: a (2); b (1).");
    expect(reasonsWords(f("a", "b", "c", "d", "e", "a"))).toBe("a (2); b (1); c (1); and 2 other reasons");
    expect(failedWords(f("x", "y"), "moved")).not.toContain("and others");
  });
});
