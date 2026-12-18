/**
 * The app's undo history, as in Word: every change that can be taken back is added here, the Undo
 * button in the top bar and Ctrl+Z take back the newest one, then the one before it.
 *
 * A message sent with an "Undo" action (notify(text, tone, { label: "Undo", run })) is added here
 * instead of showing a message with a button (see notices.tsx). Changes with the same key replace one
 * another: a screen that can only take back its own last change (Waiting for approval) keeps one entry.
 * The newest UNDO_LIMIT changes are kept. A change whose undo fails is dropped; the caller says why.
 */

/** How many changes the history keeps. */
export const UNDO_LIMIT = 20;

export interface UndoEntry {
  id: number;
  /** What the change was, as its message said it: "Date set to 2019 for 3 photos". */
  text: string;
  /** Takes the change back. It may return a promise; a rejected one counts as failed. */
  run: () => unknown;
  /** Entries with the same key replace one another. */
  key?: string;
}

export type UndoOutcome =
  | { kind: "empty" }
  | { kind: "done"; entry: UndoEntry }
  | { kind: "failed"; entry: UndoEntry; error: unknown };

export class UndoHistory {
  private list: UndoEntry[] = [];
  private next = 1;
  private listeners = new Set<() => void>();

  constructor(readonly limit = UNDO_LIMIT) {}

  /** Oldest first. */
  get entries(): readonly UndoEntry[] {
    return this.list;
  }

  get newest(): UndoEntry | undefined {
    return this.list[this.list.length - 1];
  }

  push(text: string, run: () => unknown, key?: string): UndoEntry {
    const entry: UndoEntry = { id: this.next++, text, run, key };
    const rest = key ? this.list.filter((e) => e.key !== key) : this.list;
    this.list = [...rest, entry].slice(-this.limit);
    this.changed();
    return entry;
  }

  /** Drop the entries with this key (the screen took its change back itself). */
  forget(key: string): void {
    const rest = this.list.filter((e) => e.key !== key);
    if (rest.length === this.list.length) return;
    this.list = rest;
    this.changed();
  }

  /** Take the newest entry off the history and run it. */
  async undo(): Promise<UndoOutcome> {
    const entry = this.list[this.list.length - 1];
    if (!entry) return { kind: "empty" };
    this.list = this.list.slice(0, -1);
    this.changed();
    try {
      await entry.run();
      return { kind: "done", entry };
    } catch (error) {
      return { kind: "failed", entry, error };
    }
  }

  subscribe(fn: () => void): () => void {
    this.listeners.add(fn);
    return () => void this.listeners.delete(fn);
  }

  private changed(): void {
    this.listeners.forEach((fn) => fn());
  }
}
