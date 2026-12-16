/**
 * The photo summaries the screens have loaded, by photo ID, shared by the grid, the details panel
 * and the large view, so a mark set in one shows in all at once.
 */
import { useSyncExternalStore } from "react";
import type { PhotoSummary } from "../api/types";

type Listener = () => void;

export class PhotoStore {
  private photos = new Map<number, PhotoSummary>();
  private listeners = new Set<Listener>();
  private version = 0;

  get(id: number): PhotoSummary | undefined {
    return this.photos.get(id);
  }

  put(list: PhotoSummary[]): void {
    for (const p of list) this.photos.set(p.photo_id, p);
    this.changed();
  }

  patch(ids: Iterable<number>, change: (p: PhotoSummary) => PhotoSummary): void {
    let any = false;
    for (const id of ids) {
      const p = this.photos.get(id);
      if (p) {
        this.photos.set(id, change(p));
        any = true;
      }
    }
    if (any) this.changed();
  }

  subscribe = (fn: Listener): (() => void) => {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  };

  getVersion = (): number => this.version;

  private changed(): void {
    this.version++;
    for (const fn of this.listeners) fn();
  }
}

export const photoStore = new PhotoStore();

/** Re-render when any loaded photo changes. */
export function usePhotoStoreVersion(store: PhotoStore = photoStore): number {
  return useSyncExternalStore(store.subscribe, store.getVersion);
}
