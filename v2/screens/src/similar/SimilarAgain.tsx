/**
 * The details panel's line for a photo whose stack was decided before (CC-046): "You kept these 3"
 * and "Compare these 3 again", which opens the kept photos side by side to change one's mind. The
 * count is the stack's photos still in the archive, asked again whenever the stacks change; with
 * fewer than two left, nothing shows. Open stacks show in the Issues box instead.
 */
import { useEffect, useState, useSyncExternalStore } from "react";
import { Layers } from "lucide-react";
import { call } from "../api/client";
import { openStack, stackStore } from "./stacks";

export function SimilarAgain({ photoId }: { photoId: number }) {
  const version = useSyncExternalStore(stackStore.subscribe, stackStore.getVersion);
  const [count, setCount] = useState(0);

  useEffect(() => setCount(0), [photoId]);
  useEffect(() => {
    let live = true;
    call("similar/list_similar_groups", { photo_id: photoId, page_size: 10 })
      .then((p) => {
        const decided = p.items.find((g) => g.status !== "open" && g.count >= 2);
        const open = p.items.some((g) => g.status === "open" && g.count >= 2);
        if (live) setCount(decided && !open ? decided.count : 0);
      })
      .catch(() => live && setCount(0));
    return () => {
      live = false;
    };
  }, [photoId, version]);

  if (count < 2) return null;
  return (
    <div className="sim-again" role="region" aria-label="Similar photos">
      <Layers size={14} aria-hidden="true" />
      <span className="grow">
        <strong>Similar photos</strong>
        <span className="muted"> · You kept these {count}</span>
      </span>
      <button className="btn" onClick={() => openStack(photoId)}>
        Compare these {count} again
      </button>
    </div>
  );
}
