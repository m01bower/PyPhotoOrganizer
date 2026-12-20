/**
 * CC-087: a choice lasts over a restart. The browser's storage belongs to the engine's address and the port changes
 * at each start, so every choice also goes to the engine; nothing may write localStorage on its own.
 */
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { fakeEngine, type FakeEngine } from "../test/fakeEngine";
import { keepChoice, onChoice, readChoice } from "./choices";

const SRC = join(__dirname, "..");
const files = (dir: string): string[] =>
  readdirSync(dir).flatMap((f) => {
    const p = join(dir, f);
    return statSync(p).isDirectory() ? files(p) : /\.tsx?$/.test(f) && !/\.test\./.test(f) ? [p] : [];
  });

let engine: FakeEngine;
beforeEach(() => {
  localStorage.clear();
  engine = fakeEngine(1);
  engine.on("settings/update_screen_choices", (p) => p.changes);
});
afterEach(() => {
  delete window.__pyphotoChoices;
  engine.restore();
});

describe("choices that last", () => {
  it("go to the engine as well as the browser, once for each change", async () => {
    window.__pyphotoChoices = { kept: {} };
    keepChoice("pyphoto.theme", "dark");
    keepChoice("pyphoto.theme", "dark");
    expect(readChoice("pyphoto.theme")).toBe("dark");
    await vi.waitFor(() => expect(engine.callsTo("settings/update_screen_choices")).toEqual([{ changes: { "pyphoto.theme": "dark" } }]));
  });

  it("stay in the browser alone on a server, where the address does not change", async () => {
    keepChoice("pyphoto.theme", "light");
    await new Promise((r) => setTimeout(r, 20));
    expect(readChoice("pyphoto.theme")).toBe("light");
    expect(engine.callsTo("settings/update_screen_choices")).toEqual([]);
  });

  it("reach the app's other windows", () => {
    const heard = vi.fn();
    const stop = onChoice(["pyphoto.theme"], heard);
    window.dispatchEvent(new StorageEvent("storage", { key: "pyphoto.textSize" }));
    expect(heard).not.toHaveBeenCalled();
    window.dispatchEvent(new StorageEvent("storage", { key: "pyphoto.theme" }));
    expect(heard).toHaveBeenCalledTimes(1);
    stop();
  });

  it("have one way in: no other file touches localStorage (state/changes.ts only signals the other windows)", () => {
    const users = files(SRC).filter((f) => /\blocalStorage\s*[.[]/.test(readFileSync(f, "utf8"))).map((f) => f.slice(SRC.length + 1));
    expect(users.sort()).toEqual(["state/changes.ts", "state/choices.ts"]);
  });
});

describe("boot.js, before the first paint", () => {
  const boot = () => new Function(readFileSync(join(SRC, "../public/boot.js"), "utf8"))();
  afterEach(() => {
    for (const k of ["theme", "accent", "textSize"]) delete document.documentElement.dataset[k];
  });
  it("sets the kept theme, accent and text size", () => {
    localStorage.setItem("pyphoto.theme", "light");
    localStorage.setItem("pyphoto.accent", "green");
    localStorage.setItem("pyphoto.textSize", "large");
    boot();
    expect({ ...document.documentElement.dataset }).toMatchObject({ theme: "light", accent: "green", textSize: "large" });
  });
  it("is loaded in the page's head, after the kept choices and before the app", () => {
    const html = readFileSync(join(SRC, "../index.html"), "utf8");
    const at = ["/screen-choices.js", "/boot.js", "</head>", "/src/main.tsx"].map((x) => html.indexOf(x));
    expect(at.every((x) => x > 0)).toBe(true);
    expect([...at].sort((a, b) => a - b)).toEqual(at);
  });
});
