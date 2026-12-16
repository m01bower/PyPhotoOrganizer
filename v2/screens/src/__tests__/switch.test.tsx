import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it } from "vitest";
import { Switch } from "../components/Switch";
import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";

// The CSS as written (Vitest does not load stylesheets).
const SRC = join(__dirname, "..");
const read = (rel: string) => readFileSync(join(SRC, rel), "utf8");
const styles = read("styles.css");
const theme = read("theme/theme.css");

function Live() {
  const [on, setOn] = useState(false);
  return <Switch on={on} label="Write as tags" note="Off: shown in the app only." onToggle={() => setOn((x) => !x)} />;
}

describe("the one switch", () => {
  it("is a switch whose state is in aria-checked and the on class", () => {
    render(<Live />);
    const sw = screen.getByRole("switch", { name: "Write as tags" });
    expect(sw).toHaveAttribute("aria-checked", "false");
    expect(sw).toHaveClass("switch");
    expect(sw).not.toHaveClass("on");
    fireEvent.click(sw);
    expect(sw).toHaveAttribute("aria-checked", "true");
    expect(sw).toHaveClass("switch", "on");
    fireEvent.click(sw);
    expect(sw).toHaveAttribute("aria-checked", "false");
    expect(sw).not.toHaveClass("on");
  });

  it("is blue when on and grey when off in both themes, with a focus ring", () => {
    expect(styles).toMatch(/\.switch\.on \{ background: var\(--switch-on\); \}/);
    expect(styles).toMatch(/\.switch \{[^}]*background: var\(--switch-off\)/);
    expect(styles).toMatch(/\.switch:focus-visible \{ outline: 2px solid var\(--focus\)/);
    // Both themes define the tokens; on is a blue, off a grey.
    const values = [...theme.matchAll(/--switch-(on|off): (#[0-9a-f]{6});/g)].map((m) => [m[1], m[2]] as const);
    expect(values.filter(([k]) => k === "on")).toHaveLength(2);
    expect(values.filter(([k]) => k === "off")).toHaveLength(2);
    for (const [k, hex] of values) {
      const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
      if (k === "on") expect(b - r).toBeGreaterThan(60); // clearly blue
      else expect(Math.max(r, g, b) - Math.min(r, g, b)).toBeLessThan(20); // neutral grey
    }
  });

  it("segmented choices and toggle buttons are filled with the accent when on", () => {
    expect(styles).toMatch(/\.seg button\.on \{ background: var\(--accent\); color: var\(--accent-text\)/);
    expect(styles).toMatch(/\.btn\.on \{ background: var\(--accent\)/);
    expect(styles).toMatch(/\.pill\.on \{ background: var\(--accent\)/);
    expect(styles).toMatch(/input\[type="checkbox"\], input\[type="radio"\] \{ accent-color: var\(--switch-on\)/);
  });

  it("the album editor's switches use it", async () => {
    const { Switch: AlbumSwitch } = await import("../albums/parts");
    expect(AlbumSwitch).toBe(Switch);
  });
});

/** WCAG contrast of two #rrggbb colours. */
function contrast(a: string, b: string): number {
  const lum = (h: string) => {
    const [r, g, bl] = [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16) / 255).map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
    return 0.2126 * r + 0.7152 * g + 0.0722 * bl;
  };
  const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p);
  return (x + 0.05) / (y + 0.05);
}

describe("text contrast", () => {
  const block = (sel: string) => theme.slice(theme.indexOf(sel), theme.indexOf("}", theme.indexOf(sel)));
  const token = (blk: string, name: string) => blk.match(new RegExp(`--${name}: (#[0-9a-f]{6});`))![1];
  it.each([":root,", '[data-theme="light"] {'])("every text colour reaches 4.5:1 on every surface (%s)", (sel) => {
    const blk = block(sel);
    for (const fg of ["text", "text-2", "muted", "accent", "amber", "red", "green", "orange"])
      for (const bg of ["bg", "surface", "surface-2", "surface-3", "heading"]) expect(contrast(token(blk, fg), token(blk, bg)), `${fg} on ${bg}`).toBeGreaterThanOrEqual(4.5);
  });

  it("no thin weights anywhere", () => {
    const files = (readdirSync(SRC, { recursive: true }) as string[]).filter((f) => f.endsWith(".css"));
    expect(files.length).toBeGreaterThan(10);
    for (const f of files) expect(read(f), f).not.toMatch(/font-weight:\s*(100|200|300|lighter)/);
  });
});
