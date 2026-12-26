/** Every call a screen makes that changes something has a decision about Undo (test/undoDecisions.ts, CC-091). */
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join, relative } from "node:path";
import { describe, expect, it } from "vitest";
import { ELSEWHERE, UNDO_DECISIONS, UTILITIES_WITHOUT_STEP } from "../test/undoDecisions";
import { FINAL } from "../utilities/UtilitiesWindow";

const SRC = join(__dirname, "..");
const read = (f: string) => readFileSync(join(SRC, f), "utf8");
const API = read("api/types.ts");
const CALLS = new Set([...API.matchAll(/"([a-z]+\/[a-z_]+)"/g)].map((m) => m[1]));
/** Only reads: the same rule as state/changes.ts. */
const READS = /^[a-z]+\/(get|list|find|preview|check)_/;

function files(dir: string): string[] {
  return readdirSync(dir).flatMap((n) => {
    const p = join(dir, n);
    if (statSync(p).isDirectory()) return /^(__tests__|test|api)$/.test(n) ? [] : files(p);
    return /\.tsx?$/.test(n) && !/\.test\./.test(n) && p !== join(SRC, "state", "changes.ts") ? [relative(SRC, p)] : [];
  });
}

/** "module/function xN" for the changing calls a source names, however the name reaches call(). */
export function changingCalls(source: string): string[] {
  const n = new Map<string, number>();
  for (const m of source.matchAll(/["'`]([a-z]+\/[a-z_]+)["'`]/g)) if (CALLS.has(m[1]) && !READS.test(m[1])) n.set(m[1], (n.get(m[1]) ?? 0) + 1);
  return [...n].map(([fn, k]) => (k > 1 ? `${fn} x${k}` : fn));
}

const decided = (file: string) =>
  Object.values(UNDO_DECISIONS[file] ?? {}).flatMap((s) => s.split(/ (?!x\d)/));

describe("every changing call has a decision about Undo", () => {
  it("in every screen, none new, none gone", () => {
    const wrong: string[] = [];
    const seen = files(SRC);
    for (const f of seen) {
      const has = changingCalls(read(f));
      const says = decided(f);
      for (const c of has) if (!says.includes(c)) wrong.push(`${f}: ${c} is not decided`);
      for (const c of says) if (!has.includes(c)) wrong.push(`${f}: ${c} is decided, but the file does not have it`);
    }
    for (const f of Object.keys(UNDO_DECISIONS)) if (!seen.includes(f)) wrong.push(`${f} is gone`);
    expect(wrong, "Decide it in src/test/undoDecisions.ts").toEqual([]);
  });

  it("a file that says undo or final has such a step", () => {
    for (const [f, d] of Object.entries(UNDO_DECISIONS)) {
      const source = read(f);
      // A Settings page's step is given by useSetting or offerSettingUndo with an undo spec (settings/parts.tsx, CC-102).
      if (d.undo) expect(source, f).toMatch(/label: "Undo"|offerSettingUndo\(|useSetting<[^>]+>\([^\n]*_UNDO\)/);
      if (d.final) expect(source, f).toMatch(/\bfinal:/);
      if (d.elsewhere) expect(read(ELSEWHERE[f]), f).toMatch(/\bfinal:/);
    }
  });

  it("a new call is seen, and so is one more of the same", () => {
    expect(changingCalls('call("ratings/set_rating", {}); call("filters/get_photo", {})')).toEqual(["ratings/set_rating"]);
    expect(changingCalls('a ? "ratings/set_rating" : call("ratings/set_rating", {})')).toEqual(["ratings/set_rating x2"]);
  });

  it("every utility has one too", () => {
    const keys = [...API.match(/type UtilityKey = ([^;]+);/)![1].matchAll(/"([a-z_]+)"/g)].map((m) => m[1]);
    // "import" is not started from the Utilities window
    expect([...Object.keys(FINAL), ...UTILITIES_WITHOUT_STEP, "import"].sort()).toEqual(keys.sort());
  });
});
