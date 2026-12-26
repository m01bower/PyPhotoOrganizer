/**
 * Which photos sit in an open similar stack, for the grid's stack badge (Spec 7, Grid: "stack"
 * is a small corner badge), and the one event every way into the compare view sends.
 *
 * PhotoSummary has no stack field, so the IDs come from the filter engine's "Several almost the
 * same" issue (similar_stack), which L4 puts in step with the open stacks whenever its stacks are
 * listed (CC-046): so loadStacks asks L4 first. One call per page of 1,000, loaded when Photo Review
 * opens, after every stack decision and Undo, and after the grid reloads (a Delete or a restore).
 */
import { useSyncExternalStore } from "react";
import { call } from "../api/client";
import { makeFilter } from "../api/filters";
import type { Page, PhotoSummary } from "../api/types";

type Listener = () => void;

const MAX_PAGES = 20;
export const OPEN_STACK_EVENT = "pyphoto:open-stack";

class StackStore {
  private ids = new Set<number>();
  private listeners = new Set<Listener>();
  private version = 0;

  has = (id: number): boolean => this.ids.has(id);

  set(ids: Iterable<number>): void {
    const next = new Set(ids);
    if (next.size === this.ids.size && [...next].every((id) => this.ids.has(id))) return; // nothing moved
    this.ids = next;
    this.version++;
    for (const fn of this.listeners) fn();
  }

  touch(): void {
    this.version++;
    for (const fn of this.listeners) fn();
  }

  subscribe = (fn: Listener): (() => void) => {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  };

  getVersion = (): number => this.version;
}

export const stackStore = new StackStore();

/** Reload the stacked photo IDs. Failures leave the badges as they were (the grid still works). */
export async function loadStacks(): Promise<void> {
  // L4 puts the stack flags in step (a decision, Undo, Delete or restore) before it answers.
  await call("similar/list_similar_groups", { page_size: 1 }).catch(() => undefined);
  const filter = makeFilter([{ type: "rule", kind: "issue", issues: ["similar_stack"] }]);
  const ids: number[] = [];
  let cursor: string | null = null;
  for (let i = 0; i < MAX_PAGES; i++) {
    const page: Page<PhotoSummary> = await call("filters/list_photos", { filter, cursor, page_size: 1000 });
    ids.push(...page.items.map((p) => p.photo_id));
    cursor = page.next_cursor;
    if (!cursor) break;
  }
  stackStore.set(ids);
}

/** After a stack decision or Undo: reload the flags, and re-render what shows a stack even when the
 * same photos stay flagged (a count or a settled stack's panel may have changed). */
export async function reloadStacks(): Promise<void> {
  await loadStacks();
  stackStore.touch();
}

/** True when the photo is in an open stack; re-renders when the stacks change. */
export function useInStack(photoId: number): boolean {
  useSyncExternalStore(stackStore.subscribe, stackStore.getVersion);
  return stackStore.has(photoId);
}

/** Ask Photo Review to open the compare view on the photo's stack (badge, Issues box, menu). */
export function openStack(photoId: number): void {
  window.dispatchEvent(new CustomEvent<number>(OPEN_STACK_EVENT, { detail: photoId }));
}

/** What Undo says after Stack these (CC-091, CC-100): a stack made by hand stays. */
export const STACKED_FINAL = "the stack stays; open it in Stacks and choose Keep all to keep them apart.";

type Say = (text: string, tone?: "info" | "done" | "warn" | "error", action?: undefined, options?: { final?: string }) => void;

/**
 * "Stack these" (CC-100, and from CC-102 also the grid's right-click and Compare side by side): the photos join the
 * open stack one of them is in, or form a new one. The engine's refusal (two open stacks: CONFLICT) is said in its
 * own plain words. Resolves to the stack, or null when it was refused.
 */
export async function stackThese(ids: number[], notify: Say, fail: (e: unknown, doing?: string) => void): Promise<number | null> {
  if (ids.length < 2) {
    notify("Choose two or more photos to stack.", "info");
    return null;
  }
  try {
    const g = await call("similar/create_similar_stack", { photo_ids: ids });
    notify(`Stacked: ${g.count} photos are now in one stack.`, "done", undefined, { final: STACKED_FINAL });
    reloadStacks().catch(() => undefined);
    return g.group_id;
  } catch (e) {
    fail(e, "Stacking the photos");
    return null;
  }
}
