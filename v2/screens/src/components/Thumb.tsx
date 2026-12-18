/**
 * The one small photo every grid and strip shows, with the Edited badge (Spec 7, Grid: "edited ...
 * bottom right"), so no screen can leave the badge out.
 *
 * "Edited" is the photo's edit state (CC-040): an active edit instruction, or a turn or flip of its
 * own. Filters' summaries carry it as `is_edited`; summaries from other modules (albums, similar,
 * places, review, Trash) leave it out, so the badge asks filters.list_edited_photos (CC-053) for those,
 * a few hundred photos at a time, once per photo and thumbnail version (an edit or turn raises the
 * version, so the answer is asked again).
 */
import { Pencil } from "lucide-react";
import { useSyncExternalStore, type ImgHTMLAttributes } from "react";
import { call, photoImage } from "../api/client";
import type { ImageSize, PhotoSummary } from "../api/types";

type Pic = Pick<PhotoSummary, "photo_id" | "file_hash" | "thumbnail_version"> & { is_edited?: boolean | null };

const BATCH = 500;

/** What the engine said about photos whose summary did not say, by photo and thumbnail version. */
export class EditedStore {
  private known = new Map<string, boolean>();
  private waiting = new Map<number, string>();
  private asked = new Set<string>();
  private listeners = new Set<() => void>();
  private version = 0;
  private timer: ReturnType<typeof setTimeout> | null = null;

  constructor(private ask: (ids: number[]) => Promise<number[]> = (photo_ids) => call("filters/list_edited_photos", { photo_ids })) {}

  private static key(p: Pic): string {
    return `${p.photo_id}:${p.thumbnail_version ?? 1}`;
  }

  /** True, false, or undefined while the engine has not answered yet (then it is asked). */
  edited(p: Pic): boolean | undefined {
    if (typeof p.is_edited === "boolean") return p.is_edited;
    const key = EditedStore.key(p);
    if (this.known.has(key)) return this.known.get(key);
    if (!this.asked.has(key)) this.want(p.photo_id, key);
    return undefined;
  }

  private want(id: number, key: string): void {
    this.asked.add(key);
    this.waiting.set(id, key);
    this.timer ??= setTimeout(() => void this.flush(), 0);
  }

  private async flush(): Promise<void> {
    this.timer = null;
    const batch = [...this.waiting];
    this.waiting.clear();
    for (let i = 0; i < batch.length; i += BATCH) {
      const part = batch.slice(i, i + BATCH);
      try {
        const yes = new Set(await this.ask(part.map(([id]) => id)));
        for (const [id, key] of part) this.known.set(key, yes.has(id));
      } catch {
        // shown as not edited until the next change anywhere clears the answers (never asked in a loop)
        for (const [, key] of part) this.known.set(key, false);
      }
    }
    this.version++;
    for (const fn of this.listeners) fn();
  }

  /** Forget every answer: after an edit, a turn or an undo anywhere, the badges are asked again. */
  clear(): void {
    this.known.clear();
    this.asked.clear();
    this.version++;
    for (const fn of this.listeners) fn();
  }

  subscribe = (fn: () => void): (() => void) => {
    this.listeners.add(fn);
    return () => this.listeners.delete(fn);
  };

  getVersion = (): number => this.version;
}

export const editedStore = new EditedStore();

/** Whether the photo has edits (CC-040), from its summary or, when the summary does not say, the engine. */
export function useEdited(photo: Pic | null | undefined, store: EditedStore = editedStore): boolean {
  useSyncExternalStore(store.subscribe, store.getVersion);
  const answer = photo ? store.edited(photo) : false;
  return answer === true;
}

/** The small Edited badge: a pencil on a dark backing, the same in both themes. */
export function EditedBadge({ photo }: { photo: Pic | null | undefined }) {
  if (!useEdited(photo)) return null;
  return (
    <span className="badge edited" title="Edited" aria-label="Edited" data-mark="edited">
      <Pencil size={11} aria-hidden="true" />
    </span>
  );
}

interface ThumbProps extends Omit<ImgHTMLAttributes<HTMLImageElement>, "src"> {
  photo: Pic;
  size: ImageSize;
  /** In a row of small photos (a stack's strip): the thumb takes the photo's own size, not its box's. */
  inline?: boolean;
  /** Classes for the box around the photo. */
  boxClass?: string;
}

/** A small photo with its Edited badge at the bottom right. Every grid and strip uses this or PhotoCell. */
export function Thumb({ photo, size, inline = false, boxClass, alt = "", ...img }: ThumbProps) {
  return (
    <span className={`thumb${inline ? " inline" : ""}${boxClass ? ` ${boxClass}` : ""}`} data-thumb={photo.photo_id}>
      <img src={photoImage(photo, size)} alt={alt} draggable={false} {...img} />
      <span className="corner br thumb-marks">
        <EditedBadge photo={photo} />
      </span>
    </span>
  );
}
