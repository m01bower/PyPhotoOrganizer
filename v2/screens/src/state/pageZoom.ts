/**
 * Large text draws the whole page a size up (settings.css, zoom on the body). The pointer, a box's place on
 * the screen (getBoundingClientRect) and the window's size are in screen pixels; a style's left, top and width
 * are in the page's own, which are this many times bigger. Divide by pageZoom() to go from the first to the
 * second. In CSS the window's size is var(--vh) and var(--vw), never vh and vw (styles.css; largeText.test.ts
 * checks both, and that the number is the same in settings.css).
 */
export const LARGE_TEXT_ZOOM = 1.125;

export function pageZoom(): number {
  return document.documentElement.dataset.textSize === "large" ? LARGE_TEXT_ZOOM : 1;
}
