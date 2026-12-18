/**
 * The Issues box's "Several almost the same" (Spec 7 board PhotoReviewSimilar: "Issue found, see
 * all 3"): the photos of the stack as A, B, C with the sharpest named, what differs between them,
 * then Compare all side by side or Keep all. Keep all is one merge with one Undo; nothing is sent
 * to Trash. The compare view opens through openStack, like the stack badge and the C key.
 */
import { useEffect, useState, useSyncExternalStore } from "react";
import { call } from "../api/client";
import { Thumb } from "../components/Thumb";
import type { MergeView } from "../api/types";
import { useNotices } from "../state/notices";
import { openStack, reloadStacks, stackStore } from "./stacks";
import { labelList, rowLabel } from "./words";

export function SimilarIssue({ photoId, onChanged }: { photoId: number; onChanged: () => void }) {
  const { notify, fail } = useNotices();
  const [view, setView] = useState<MergeView | null>(null);
  const [busy, setBusy] = useState(false);
  // Asked again whenever the stacks change (a decision, Undo, Delete or restore): never a stale count.
  const version = useSyncExternalStore(stackStore.subscribe, stackStore.getVersion);

  useEffect(() => setView(null), [photoId]);
  useEffect(() => {
    let live = true;
    call("similar/list_similar_groups", { photo_id: photoId, status: "open", page_size: 1 })
      .then((p) => (p.items[0] ? call("merge/get_merge_view", { kind: "similar_group", target_id: p.items[0].group_id }) : null))
      .then((v) => live && setView(v))
      .catch(() => live && setView(null));
    return () => {
      live = false;
    };
  }, [photoId, version]);

  const photos = (view?.columns ?? []).filter((c) => c.photo);
  const n = photos.length;
  const differs = (view?.rows ?? []).filter((r) => r.differs && r.field !== "taken").map((r) => rowLabel(r.field, r.label));

  const keepAll = async () => {
    if (!view || busy) {
      if (!view) notify("Still finding the photos of this stack; try again in a moment.", "info");
      return;
    }
    setBusy(true);
    try {
      const ids = photos.map((c) => c.photo!.photo_id);
      const r = await call("merge/approve_merge", { kind: "similar_group", target_id: view.target_id, kept_photo_ids: ids, choices: {} });
      reloadStacks().catch(() => undefined);
      onChanged();
      notify(`Kept all ${ids.length}; this stack will not be flagged again.`, "done", {
        label: "Undo",
        run: () =>
          void call("merge/undo_merge", { merge_id: r.merge_id })
            .then(() => {
              reloadStacks().catch(() => undefined);
              onChanged();
              notify("Undone: the stack is back.", "done");
            })
            .catch((e) => fail(e, "Undo")),
      });
    } catch (e) {
      fail(e, "Keeping all of them");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="sim-issue">
      <span className="muted">{n > 0 ? `${n} photos, taken seconds apart.` : "They were taken seconds apart."}</span>
      {n > 0 && (
        <div className="sim-issue-thumbs">
          {photos.map((c) => (
            <button
              key={c.source}
              className={`sim-issue-thumb${c.photo!.photo_id === photoId ? " this" : ""}`}
              title={`Compare all ${n} side by side`}
              onClick={() => openStack(photoId)}
            >
              <Thumb photo={c.photo!} size="small" alt={c.photo!.file_name} />
              <span className="letter">{c.letter}</span>
              {view?.suggestion === c.source && <span className="pick">Sharpest</span>}
            </button>
          ))}
        </div>
      )}
      {differs.length > 0 && <span className="sim-issue-differs">Different in each: {labelList(differs).toLowerCase()}</span>}
      <div className="sim-issue-buttons">
        <button className="btn primary" onClick={() => openStack(photoId)}>
          {n ? `Compare all ${n} side by side` : "Compare side by side"}
        </button>
        <button className="btn" onClick={() => void keepAll()}>
          {busy ? "Keeping…" : n ? `Keep all ${n}` : "Keep all"}
        </button>
      </div>
    </div>
  );
}
