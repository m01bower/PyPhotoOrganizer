/**
 * Large text is a zoom of the whole page, so 100vh was 1013 px in a 900 px window and the tool bar lay under its edge.
 * Every window size in the CSS goes through --vh and --vw, which Large text makes smaller. Also here: the boxes whose
 * contents were cut off (tools of the editor, compare's buttons) and the printed page.
 */
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { LARGE_TEXT_ZOOM } from "./pageZoom";

const SRC = join(__dirname, "..");
const cssFiles = (dir: string): string[] =>
  readdirSync(dir).flatMap((f) => {
    const p = join(dir, f);
    return statSync(p).isDirectory() ? cssFiles(p) : f.endsWith(".css") ? [p] : [];
  });
const read = (f: string) => readFileSync(join(SRC, f), "utf8").replace(/\/\*[^]*?\*\//g, "");

/** The CSS without its @media print blocks: paper has its own sizes. */
function onScreen(css: string): string {
  let out = css;
  for (let i = out.indexOf("@media print"); i >= 0; i = out.indexOf("@media print")) {
    let depth = 0;
    let j = out.indexOf("{", i);
    do {
      if (out[j] === "{") depth++;
      if (out[j] === "}") depth--;
      j++;
    } while (depth > 0 && j < out.length);
    out = out.slice(0, i) + out.slice(j);
  }
  return out;
}
const rule = (css: string, selector: string) => css.split(`${selector} {`)[1]?.split("}")[0] ?? "";

describe("Large text fits the window", () => {
  it("no window size in the CSS goes round --vh and --vw", () => {
    const raw = cssFiles(SRC).flatMap((f) =>
      [...onScreen(readFileSync(f, "utf8").replace(/\/\*[^]*?\*\//g, "")).matchAll(/[^;{}]*\b[\d.]+v[hw]\b[^;{}]*/g)]
        .map((m) => m[0].trim())
        .filter((d) => !/^--v[hw]:/.test(d))
        .map((d) => `${f.slice(SRC.length + 1)}: ${d}`),
    );
    expect(raw).toEqual([]);
  });
  it("the zoom is the same number in the CSS and for the pointer", () => {
    const css = read("settings/settings.css");
    expect(css).toMatch(new RegExp(`zoom:\\s*${LARGE_TEXT_ZOOM}\\b`));
    expect(css).toMatch(new RegExp(`--vh:\\s*calc\\(1vh / ${LARGE_TEXT_ZOOM}\\)`));
    expect(css).toMatch(new RegExp(`--vw:\\s*calc\\(1vw / ${LARGE_TEXT_ZOOM}\\)`));
  });
  it("the photos' heading wraps, so View never lies over the right panel", () => {
    expect(rule(read("styles.css"), ".grid-head")).toMatch(/flex-wrap:\s*wrap/);
  });
});

describe("nothing is cut off", () => {
  it("the editor's tools are as wide as their names, and compare's buttons go on a new row when they do not fit", () => {
    expect(rule(read("edit/edit.css"), ".ed-tools")).toMatch(/max-content/);
    const tool = rule(read("edit/edit.css"), ".ed-tools .btn");
    expect(tool).not.toMatch(/overflow:\s*hidden/);
    expect(rule(read("similar/similar.css"), ".compare-actions")).toMatch(/flex-wrap:\s*wrap/);
    expect(rule(read("similar/similar.css"), ".compare-top > *")).toMatch(/flex:\s*none/);
    expect(rule(read("similar/similar.css"), ".compare-top"), "long words must not widen the bar").toMatch(/min-width:\s*0/);
  });
  it("a printed photo fills its page, however small its file", () => {
    for (const sel of [".print-page img", ".print-paper img"]) {
      const r = rule(read("styles.css"), sel);
      expect(r, sel).toMatch(/(^|[^-])width:\s*100%/);
      expect(r, sel).toMatch(/object-fit:\s*contain/);
    }
  });
});
