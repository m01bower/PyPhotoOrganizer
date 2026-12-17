/**
 * The stack badge in a photo's bottom-right corner (Spec 7, Grid; Spec 3, Comparing before
 * choosing: compare also opens from the stack badge): the stack icon and how many photos are in
 * the stack. Clicking it opens the compare view.
 */
import { useEffect, useState, useSyncExternalStore } from "react";
import { Layers } from "lucide-react";
import { call } from "../api/client";
import { openStack, stackStore, useInStack } from "./stacks";

/** Stack sizes already asked for, per photo, for the current stacks (cleared when they change). */
const sizes = new Map<string, Promise<number | null>>();

function stackSize(photoId: number, version: number): Promise<number | null> {
  const key = `${version}:${photoId}`;
  let got = sizes.get(key);
  if (!got) {
    got = call("similar/list_similar_groups", { photo_id: photoId, status: "open", page_size: 1 })
      .then((p) => p.items[0]?.count ?? null)
      .catch(() => null);
    sizes.set(key, got);
  }
  return got;
}

export function StackBadge({ photoId }: { photoId: number }) {
  const inStack = useInStack(photoId);
  const version = useSyncExternalStore(stackStore.subscribe, stackStore.getVersion);
  const [count, setCount] = useState<number | null>(null);
  useEffect(() => {
    if (!inStack) return;
    let live = true;
    void stackSize(photoId, version).then((n) => live && setCount(n));
    return () => {
      live = false;
    };
  }, [inStack, photoId, version]);
  if (!inStack) return null;
  return (
    <button
      className="badge stack-badge"
      title="Several almost the same: compare side by side"
      aria-label="Similar photos: compare side by side"
      onClick={(e) => {
        e.stopPropagation();
        openStack(photoId);
      }}
      onDoubleClick={(e) => e.stopPropagation()}
    >
      <Layers size={11} aria-hidden="true" />
      {count !== null && <span>{count}</span>}
    </button>
  );
}
