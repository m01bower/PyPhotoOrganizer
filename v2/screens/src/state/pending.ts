/**
 * Changes on their way to the engine. Undo waits for them: R and then Ctrl+Z at once took back an older change,
 * because the turn's own Undo step is only added once the engine has answered.
 */
let open = 0;
const listeners = new Set<() => void>();

/** A change has started; call the answer when it has ended, whether it worked or not. */
export function startChange(): () => void {
  open++;
  let ended = false;
  return () => {
    if (ended) return;
    ended = true;
    open--;
    if (!open) [...listeners].forEach((l) => l());
  };
}

/** Several calls that are one change to the person (save, then read the new state, then add the Undo step). */
export async function whileChanging<T>(run: () => Promise<T>): Promise<T> {
  const end = startChange();
  try {
    return await run();
  } finally {
    end();
  }
}

export const changePending = (): boolean => open > 0;

/** How long Undo waits for a change being saved before it says so instead. */
export const PENDING_WAIT_MS = 8000;

/** Resolves true once nothing is being saved (and what followed the answer has run: the Undo step was added),
 * false when it takes too long. */
export function changesSettled(ms = PENDING_WAIT_MS): Promise<boolean> {
  if (!open) return Promise.resolve(true);
  return new Promise((resolve) => {
    const done = (ok: boolean) => {
      clearTimeout(limit);
      listeners.delete(look);
      resolve(ok);
    };
    // after the answer, one turn of the page's own work, in which a following call may start
    const look = () => setTimeout(() => !open && listeners.has(look) && done(true), 0);
    const limit = setTimeout(() => done(false), ms);
    listeners.add(look);
  });
}

let line: Promise<unknown> = Promise.resolve();
/** Run one after another, in the order asked: R pressed three times quickly is three turns, three Undo steps. */
export function inTurn<T>(run: () => Promise<T>): Promise<T> {
  const end = startChange();
  const mine = line.then(run);
  line = mine.catch(() => undefined);
  return mine.finally(end);
}
