/**
 * Fetch photos the screens have not loaded yet into the photo store (26 Dec 2026).
 *
 * The large view and its strip draw from photoStore, which the grid fills page by page. Opened from Compare side
 * by side, Look-alikes, a stack or a photo far down the list, some of its photos were never on the grid's page:
 * their cells were empty and the big view white. useLoadPhotos fetches every missing one (one list call per
 * thousand, then get_photo for any the list leaves out, such as a photo just moved to the vault) and says which
 * are still on their way and which could not be found.
 */
import { useEffect, useState } from "react";
import { call } from "../api/client";
import { makeFilter } from "../api/filters";
import type { PhotoSummary } from "../api/types";
import { photoStore, usePhotoStoreVersion } from "./photoStore";

const CHUNK = 1000;
/** Asked for already (or on their way): never asked twice in a row while the screen is open. */
const asked = new Set<number>();
/** Not found by the engine: shown as "could not be shown" rather than loading for ever. */
const missing = new Set<number>();

/** Fetch the photos among `ids` that are not in the store. Resolves when every answer is in. */
export async function loadPhotos(ids: number[]): Promise<void> {
  const want = [...new Set(ids)].filter((id) => photoStore.get(id) === undefined && !asked.has(id));
  if (!want.length) return;
  want.forEach((id) => asked.add(id));
  try {
    const got: PhotoSummary[] = [];
    for (let i = 0; i < want.length; i += CHUNK) {
      const part = want.slice(i, i + CHUNK);
      const filter = { ...makeFilter([{ type: "rule", kind: "photo_ids", photo_ids: part }]), include_in_review: true };
      try {
        const page = await call("filters/list_photos", { filter, page_size: part.length });
        got.push(...page.items);
      } catch {
        /* the one-by-one fetch below still tries */
      }
    }
    if (got.length) photoStore.put(got);
    const left = want.filter((id) => photoStore.get(id) === undefined);
    const one = await Promise.all(
      left.map((id) =>
        call("filters/get_photo", { photo_id: id })
          .then((d) => d.summary)
          .catch(() => {
            missing.add(id);
            return null;
          }),
      ),
    );
    const found = one.filter((p): p is PhotoSummary => p !== null && p !== undefined);
    if (found.length) photoStore.put(found);
  } finally {
    want.forEach((id) => asked.delete(id));
  }
}

/** For tests: forget what was asked and not found. */
export function resetLoadPhotos(): void {
  asked.clear();
  missing.clear();
}

/**
 * Keep the photos `ids` in the store: fetches the missing ones whenever the list changes. Returns, for an ID,
 * "ready", "loading" or "missing" (the engine has no such photo).
 */
export function useLoadPhotos(ids: number[]): (id: number) => "ready" | "loading" | "missing" {
  usePhotoStoreVersion();
  const [, setTick] = useState(0);
  const key = ids.join(",");
  useEffect(() => {
    let live = true;
    void loadPhotos(ids).finally(() => live && setTick((t) => t + 1));
    return () => {
      live = false;
    };
    // the key says when the list changed
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  return (id) => (photoStore.get(id) ? "ready" : missing.has(id) ? "missing" : "loading");
}
