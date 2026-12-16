/**
 * The Issues box's "Compare side by side" for a photo that looks like a duplicate: it asks the
 * review screens (useReviewScreens) to open the photo's duplicate group in the compare view.
 */
export const OPEN_COPIES_EVENT = "pyphoto:open-copies";

export function openCopies(photoId: number): void {
  window.dispatchEvent(new CustomEvent<number>(OPEN_COPIES_EVENT, { detail: photoId }));
}
