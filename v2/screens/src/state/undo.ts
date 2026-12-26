/**
 * The app's undo history, as in Word: every change that can be taken back is added here, the Undo
 * button in the top bar and Ctrl+Z take back the newest one, then the one before it.
 *
 * A message sent with an "Undo" action (notify(text, tone, { label: "Undo", run })) is added here
 * instead of showing a message with a button (see notices.tsx). Changes with the same key replace one
 * another: a window that can only take back its own last change keeps one entry.
 * The newest UNDO_LIMIT changes are kept. A change whose undo fails is dropped; the caller says why.
 *
 * A change that has no undo (an approval) is added too, marked `final` with the reason: Undo then says so and changes
 * nothing, where it took back an older change of another photo (CC-089).
 *
 * `run` returns the promise of the change it makes, so only the outcome is said, once: "Undone: …" after it went
 * through, or why it could not. (Started and not waited for, it said "Undone" at once and then, beside it, that
 * there was nothing to undo.) One undo at a time: a second Ctrl+Z waits for the first.
 */

/** How many changes the history keeps. */
export const UNDO_LIMIT = 20;

export interface UndoEntry {
  id: number;
  /** What the change was, as its message said it: "Date set to 2019 for 3 photos". */
  text: string;
  /** Takes the change back. It may return a promise; a rejected one counts as failed. A text it gives is said
   * in place of "Undone: …". */
  run: () => unknown;
  /** Entries with the same key replace one another. */
  key?: string;
  /** The windows that were open when the change was made (none: on the screen itself). Ctrl+Z pressed in a
   * window takes back only a change made in it. */
  madeIn: readonly Element[];
  /** Ctrl+Z asks first, naming the change, wherever it is pressed (settings changes, CC-102). */
  askFirst?: boolean;
}

/** The newest change has no undo: nothing was changed. */
export class NoUndo extends Error {}

export type UndoOutcome =
  | { kind: "empty" }
  | { kind: "done"; entry: UndoEntry; said?: string }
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

  push(text: string, run: () => unknown, key?: string, madeIn: readonly Element[] = [], askFirst = false): UndoEntry {
    const entry: UndoEntry = { id: this.next++, text, run, key, madeIn, askFirst };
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

  private last: Promise<unknown> = Promise.resolve();

  /** Take the newest entry off the history and run it, after any undo still running. */
  undo(): Promise<UndoOutcome> {
    const mine = this.last.then(() => this.takeBack());
    this.last = mine;
    return mine;
  }

  private async takeBack(): Promise<UndoOutcome> {
    const entry = this.list[this.list.length - 1];
    if (!entry) return { kind: "empty" };
    this.list = this.list.slice(0, -1);
    this.changed();
    try {
      const said = await entry.run();
      return { kind: "done", entry, said: typeof said === "string" ? said : undefined };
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
