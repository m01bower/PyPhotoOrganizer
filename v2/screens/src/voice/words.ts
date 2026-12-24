/** Putting spoken words into a text box (CC-092): at the cursor, with one space either side, nothing more. */

/**
 * The box's new text and where the cursor goes. `sentence`: false for one-line boxes (search, title, tag),
 * where Whisper's full stop at the end is left off.
 */
export function putSpoken(value: string, spoken: string, start: number, end: number, sentence = false): { value: string; cursor: number } {
  let words = spoken.trim();
  if (!sentence) words = words.replace(/[.。]+$/, "");
  if (!words) return { value, cursor: end };
  const before = value.slice(0, start);
  const after = value.slice(end);
  const lead = before && !/\s$/.test(before) ? " " : "";
  const tail = after && !/^[\s.,;:!?]/.test(after) ? " " : "";
  const next = before + lead + words + tail + after;
  return { value: next, cursor: (before + lead + words).length };
}
