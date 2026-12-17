/**
 * The keys changed in Settings › Keys at work (CC-013): a press of a changed key is passed on as
 * its action's standard key, so every window's own key handling stays as it is. Presses in text
 * boxes are left alone, and a passed-on press is never passed on again.
 */
import { CHANGEABLE, matches, parseKey, type KeySpec } from "../help/keys";

const passedOn = new WeakSet<Event>();

/** Set while Settings › Keys waits for a new key, so that press is never passed on. */
export const capture = { on: false };

function typing(t: EventTarget | null): boolean {
  const el = t as HTMLElement | null;
  return !!el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.tagName === "SELECT" || el.isContentEditable);
}

/** Pairs of (the operator's key, the standard key) for the changed actions. */
export function aliases(bindings: Record<string, string>): [KeySpec, KeySpec][] {
  return CHANGEABLE.filter((i) => bindings[i.id!] && i.std).map((i) => [parseKey(bindings[i.id!]), parseKey(i.std!)]);
}

/** Handle one key press: true when it was a changed key and was passed on. */
export function passOn(e: KeyboardEvent, pairs: [KeySpec, KeySpec][]): boolean {
  if (capture.on || passedOn.has(e) || typing(e.target)) return false;
  const hit = pairs.find(([mine]) => matches(mine, e));
  if (!hit) return false;
  const std = hit[1];
  e.preventDefault();
  e.stopImmediatePropagation();
  const out = new KeyboardEvent("keydown", {
    key: std.key,
    ctrlKey: std.ctrl,
    altKey: std.alt,
    shiftKey: std.shift,
    bubbles: true,
    cancelable: true,
  });
  passedOn.add(out);
  (e.target ?? window).dispatchEvent(out);
  return true;
}
