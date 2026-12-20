/**
 * The one way the screens keep a choice (CC-087): theme, text size, tool bar, sidebar, folds, thumbnail size,
 * print and export choices and the like. Nothing else writes to localStorage (choices.test.ts checks it).
 *
 * The browser's storage belongs to the engine's address, and the engine takes a free port at each start, so on
 * its own it forgets everything at every restart. The lasting home is a file in this computer's settings folder
 * (settings/update_screen_choices). Before the page draws, the engine's /screen-choices.js puts the file's
 * choices into localStorage, once for each start of the engine; screens read them from there as before, and
 * keepChoice writes both. The choices stay this computer's, never the library's (D-22).
 *
 * On a server (no __pyphotoChoices) the address stays the same, so localStorage alone is each device's home.
 * Other windows of the app hear of a change at once (onChoice, the browser's storage event).
 */
import { useEffect, useRef } from "react";
import { call } from "../api/client";

declare global {
  interface Window {
    __pyphotoChoices?: { kept: Record<string, string> };
  }
}

/** Keys that are not choices: the note between windows (state/changes.ts) and the engine start last read for. */
const NOT_CHOICES = new Set(["pyphoto.changed", "pyphoto.keptFor"]);

let waiting: Record<string, string> = {};
let sending = false;

async function send(): Promise<void> {
  if (sending || typeof window === "undefined" || !window.__pyphotoChoices) return;
  sending = true;
  try {
    while (Object.keys(waiting).length) {
      const changes = waiting;
      waiting = {};
      try {
        await call("settings/update_screen_choices", { changes });
      } catch {
        waiting = { ...changes, ...waiting }; // sent with the next choice; this start still has them
        return;
      }
    }
  } finally {
    sending = false;
  }
}

/** The kept text of a choice, or null (none kept, or a browser that keeps nothing). */
export function readChoice(name: string): string | null {
  try {
    return localStorage.getItem(name);
  } catch {
    return null;
  }
}

type Listener = (name: string) => void;
const listeners = new Set<Listener>();

/** Keep a choice: for this start at once, and for every later one. */
export function keepChoice(name: string, value: string): void {
  if (readChoice(name) === value) return;
  try {
    localStorage.setItem(name, value);
  } catch {
    /* private mode: the choice lasts this visit, and the file still keeps it */
  }
  waiting[name] = value;
  void send();
}

if (typeof window !== "undefined") {
  window.addEventListener("storage", (e) => {
    const name = e.key;
    if (name && !NOT_CHOICES.has(name)) listeners.forEach((l) => l(name));
  });
  // The first start with the file: what this browser already keeps goes into it.
  if (window.__pyphotoChoices && !Object.keys(window.__pyphotoChoices.kept).length) {
    try {
      for (let i = 0; i < localStorage.length; i++) {
        const name = localStorage.key(i) ?? "";
        if (name.startsWith("pyphoto.") && !NOT_CHOICES.has(name)) waiting[name] = localStorage.getItem(name) ?? "";
      }
    } catch {
      /* nothing kept here */
    }
    void send();
  }
}

/** Another window of the app changed one of these choices (a name ending in "." stands for all that start so). */
export function onChoice(names: readonly string[], fn: () => void): () => void {
  const l: Listener = (name) => {
    if (names.some((n) => (n.endsWith(".") ? name.startsWith(n) : name === n))) fn();
  };
  listeners.add(l);
  return () => void listeners.delete(l);
}

/** onChoice for a component: `fn` runs when another window changed the choice. */
export function useChoiceElsewhere(name: string, fn: () => void): void {
  const latest = useRef(fn);
  latest.current = fn;
  useEffect(() => onChoice([name], () => latest.current()), [name]);
}
