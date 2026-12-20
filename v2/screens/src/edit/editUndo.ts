/**
 * Undo of edits (turns, Quick Fix, everything done in the Edit and Underwater windows) from the app's own Undo.
 *
 * The engine undoes the newest change of one photo. EditList.undo_steps (CC-090) says how many there are, so an Undo
 * step remembers the number it left behind and is refused when the photo was changed since: it never takes back
 * another change.
 */
import { call } from "../api/client";

const CHANGED_SINCE = "the photo was changed again since, in another window or by the app. Nothing was changed.";

export async function undoSteps(photoId: number): Promise<number> {
  return (await call("edits/get_edits", { photo_id: photoId })).undo_steps;
}

/** The Undo of the change just made to these photos (one step for all): `photoId` is one it changed. */
export async function undoOfLastEdit(photoId: number): Promise<() => Promise<void>> {
  const steps = await undoSteps(photoId);
  return async () => {
    if ((await undoSteps(photoId)) !== steps) throw new Error(CHANGED_SINCE);
    await call("edits/undo_edit", { photo_id: photoId });
  };
}

/**
 * What one visit to the Edit or Underwater window did: those windows have their own Undo while they are open; after
 * them, the whole visit is one step of the app's Undo (it was none: Ctrl+Z took back an older change instead).
 */
export class EditSession {
  /** Photo → its number of steps when first shown, the lowest seen since, and the number now. */
  private steps = new Map<number, { first: number; low: number; now: number }>();
  readonly changed = new Set<number>();

  note(photoId: number, steps: number): void {
    const s = this.steps.get(photoId);
    if (!s) this.steps.set(photoId, { first: steps, low: steps, now: steps });
    else {
      s.now = steps;
      s.low = Math.min(s.low, steps);
    }
  }

  /** Note these photos as they are now, before a change to several. */
  async remember(photoIds: number[], again = false): Promise<void> {
    const todo = photoIds.filter((id) => again || !this.steps.has(id));
    for (let i = 0; i < todo.length; i += 20)
      await Promise.all(todo.slice(i, i + 20).map((id) => undoSteps(id).then((n) => this.note(id, n), () => undefined)));
  }

  /** The visit's one Undo, or null when nothing is different from before it. */
  async undo(): Promise<{ photos: number; run: () => Promise<void> } | null> {
    await this.remember([...this.changed], true);
    const back = [...this.steps].filter(([, s]) => s.now > s.low);
    const forth = [...this.steps].filter(([, s]) => s.now === s.low && s.low < s.first);
    if (!back.length && !forth.length) return null;
    const run = async () => {
      for (const [id, s] of [...back, ...forth]) if ((await undoSteps(id)) !== s.now) throw new Error(CHANGED_SINCE);
      // a change to a whole dive is one step on all its photos: each is asked again, so none is taken back twice
      for (const [id, s] of back) while ((await undoSteps(id)) > s.low) await call("edits/undo_edit", { photo_id: id });
      for (const [id, s] of forth) while ((await undoSteps(id)) < s.first) await call("edits/restore_edit", { photo_id: id });
    };
    return { photos: back.length + forth.length, run };
  }
}
