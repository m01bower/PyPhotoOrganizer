/**
 * The one small photo every grid and strip shows, with the Edited badge (Spec 7, Grid: "edited ...
 * bottom right") and the Checked out badge, so no screen can leave a badge out.
 *
 * "Edited" is the photo's edit state (CC-040): an active edit instruction, or a turn or flip of its
 * own. Filters' summaries carry it as `is_edited`; summaries from other modules (albums, similar,
 * places, review, Trash) leave it out, so the badge asks filters.list_edited_photos (CC-053) for those,
 * a few hundred photos at a time, once per photo and thumbnail version (an edit or turn raises the
 * version, so the answer is asked again).
 *
 * "Checked out" is a photo out for editing in another app (Export's "Check out" tick box). No summary
 * carries it, so the badge asks checkout.list_checked_out_photos (CC-060) the same way, and only while
 * Settings › Appearance › "Show a Checked out badge on photos out for editing" is on (the default).
 */
import { LogOut, Pencil } from "lucide-react";
import { useSyncExternalStore, type ImgHTMLAttributes } from "react";
import { call, photoImage } from "../api/client";
import type { ImageSize, PhotoSummary } from "../api/types";
import { readShowCheckedOut, subscribeShowCheckedOut } from "../settings/appearance";

type Pic = Pick<PhotoSummary, "photo_id" | "file_hash" | "thumbnail_version"> & { is_edited?: boolean | null };

const BATCH = 500;

/**
 * A yes/no about photos, from the summary when it says (own), else asked of the engine in batches,
 * by photo and thumbnail version.
 */
export class PhotoFlagStore {
  private known = new Map<string, boolean>();
  private waiting = new Map<number, string>();
  private asked = new Set<string>();
  private listeners = new Set<() => void>();
  private version = 0;
  private timer: ReturnType<typeof setTimeout> | null = null;

  constructor(
    private ask: (ids: number[]) => Promise<number[]>,
    private own: (p: Pic) => boolean | null | undefined = () => undefined,
  ) {}

  private static key(p: Pic): string {
    return `${p.photo_id}:${p.thumbnail_version ?? 1}`;
  }

  /** True, false, or undefined while the engine has not answered yet (then it is asked). */
  get(p: Pic): boolean | undefined {
    const said = this.own(p);
    if (typeof said === "boolean") return said;
    const key = PhotoFlagStore.key(p);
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
        // shown as "no" until the next change anywhere clears the answers (never asked in a loop)
        for (const [, key] of part) this.known.set(key, false);
      }
    }
    this.version++;
    for (const fn of this.listeners) fn();
  }

  /** Forget every answer: after a change anywhere, the badges are asked again. */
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

/** What the engine said about photos whose summary did not say whether they are edited. */
export class EditedStore extends PhotoFlagStore {
  constructor(ask: (ids: number[]) => Promise<number[]> = (photo_ids) => call("filters/list_edited_photos", { photo_ids })) {
    super(ask, (p) => p.is_edited);
  }

  edited(p: Pic): boolean | undefined {
    return this.get(p);
  }
}

export const editedStore = new EditedStore();

/** Photos checked out for editing in another app (CC-060); cleared after every change, as editedStore is. */
export const checkedOutStore = new PhotoFlagStore((photo_ids) => call("checkout/list_checked_out_photos", { photo_ids }));

/** Whether the photo has edits (CC-040), from its summary or, when the summary does not say, the engine. */
export function useEdited(photo: Pic | null | undefined, store: EditedStore = editedStore): boolean {
  useSyncExternalStore(store.subscribe, store.getVersion);
  const answer = photo ? store.edited(photo) : false;
  return answer === true;
}

/** Whether Settings says to show the Checked out badge (this device's choice; on unless turned off). */
export function useShowCheckedOut(): boolean {
  return useSyncExternalStore(subscribeShowCheckedOut, readShowCheckedOut);
}

/** Whether the photo is checked out now; never asked of the engine while the badge is turned off. */
export function useCheckedOut(photo: Pic | null | undefined, store: PhotoFlagStore = checkedOutStore): boolean {
  const show = useShowCheckedOut();
  useSyncExternalStore(store.subscribe, store.getVersion);
  return show && !!photo && store.get(photo) === true;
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

/**
 * The Checked out badge: the photo is out for editing in another app, so changes made here meanwhile
 * may meet the copy that comes back. Large: the words in full, for the large view.
 */
export function CheckedOutBadge({ photo, large = false }: { photo: Pic | null | undefined; large?: boolean }) {
  if (!useCheckedOut(photo)) return null;
  const why = "Checked out: this photo is out for editing in another app. Check it back in from Export.";
  return (
    <span className={`badge checked-out${large ? " large" : ""}`} title={why} aria-label="Checked out" data-mark="checked-out">
      <LogOut size={large ? 16 : 11} aria-hidden="true" />
      <span>{large ? "Checked out" : "Out"}</span>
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

/** A small photo with its Edited and Checked out badges at the bottom right. Every grid and strip uses this or PhotoCell. */
export function Thumb({ photo, size, inline = false, boxClass, alt = "", ...img }: ThumbProps) {
  return (
    <span className={`thumb${inline ? " inline" : ""}${boxClass ? ` ${boxClass}` : ""}`} data-thumb={photo.photo_id}>
      <img src={photoImage(photo, size)} alt={alt} draggable={false} {...img} />
      <span className="corner br thumb-marks">
        <CheckedOutBadge photo={photo} />
        <EditedBadge photo={photo} />
      </span>
    </span>
  );
}
