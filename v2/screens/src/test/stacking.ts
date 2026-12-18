/**
 * Which window is in front, worked out from the CSS as written (Vitest does not load stylesheets):
 * each rule whose selector is only classes (.modal-back.over-top) and sets a z-index, with the
 * layers of styles.css (--z-*) resolved. A window is an element with such a rule and no ancestor
 * with one (.app makes no stacking context, so these all stack against each other); the one in
 * front has the highest z-index, and of equal ones the later in the page, as in a browser.
 */
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";

const SRC = join(__dirname, "..");

function cssFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((f) => {
    const p = join(dir, f);
    return statSync(p).isDirectory() ? cssFiles(p) : f.endsWith(".css") ? [p] : [];
  });
}

/** The layers of styles.css: --z-name -> number. */
export function layers(): Record<string, number> {
  const styles = readFileSync(join(SRC, "styles.css"), "utf8");
  const out: Record<string, number> = {};
  for (const m of styles.matchAll(/(--z-[\w-]+):\s*(\d+)\s*;/g)) out[m[1]] = Number(m[2]);
  return out;
}

export interface ZRule { selector: string; z: number; classes: number; order: number; file: string }

/** Every class-only rule with a z-index, in file order. */
export function zRules(): ZRule[] {
  const z = layers();
  const rules: ZRule[] = [];
  let order = 0;
  for (const file of cssFiles(SRC).sort()) {
    const css = readFileSync(file, "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
    for (const m of css.matchAll(/([^{}]+)\{([^{}]*)\}/g)) {
      const value = /(?:^|;)\s*z-index:\s*([^;]+)/.exec(m[2])?.[1].trim();
      if (!value) continue;
      const v = /^var\((--z-[\w-]+)\)$/.exec(value);
      const n = v ? z[v[1]] : Number(value);
      if (Number.isNaN(n) || n === undefined) throw new Error(`${file}: z-index ${value} is not a layer`);
      for (const sel of m[1].split(",").map((s) => s.trim())) {
        if (/^(\.[\w-]+)+$/.test(sel)) rules.push({ selector: sel, z: n, classes: sel.split(".").length - 1, order: order++, file });
      }
    }
  }
  return rules;
}

const RULES = zRules();

/** The z-index the CSS gives an element, or null. */
export function zOf(el: Element): number | null {
  let best: ZRule | null = null;
  for (const r of RULES) {
    if (!el.matches(r.selector)) continue;
    if (!best || r.classes > best.classes || (r.classes === best.classes && r.order > best.order)) best = r;
  }
  return best ? best.z : null;
}

/** The windows on the page (elements with a z-index and no ancestor with one), back to front. */
export function windows(root: ParentNode = document): Element[] {
  // the messages at the bottom are over everything but cover nothing: not a window
  const all = [...root.querySelectorAll("*")].filter((el) => zOf(el) !== null && !el.matches(".notices"));
  const tops = all.filter((el) => {
    for (let p = el.parentElement; p; p = p.parentElement) if (zOf(p) !== null) return false;
    return true;
  });
  // stable sort: equal layers keep page order, later in front
  return tops.map((el, i) => ({ el, i, z: zOf(el)! })).sort((a, b) => a.z - b.z || a.i - b.i).map((x) => x.el);
}

/** The window in front. */
export function front(): Element | null {
  const w = windows();
  return w.length ? w[w.length - 1] : null;
}
