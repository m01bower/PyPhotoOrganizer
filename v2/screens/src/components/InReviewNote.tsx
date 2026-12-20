/**
 * Beside the number of photos of a view: the photos it leaves out because they are still in Needs review or wait for
 * approval, with a button that shows them too (CC-091). The rule is CC-010's: searches, filters and smart albums
 * leave them out, while All photos, albums and tags show them. Said nowhere, 17 photos of an album of 40 looked like
 * 23 lost photos.
 */
import { useEffect, useState } from "react";
import { call } from "../api/client";
import type { Filter, LeftOutForReview } from "../api/types";
import { useLibraryVersion } from "../state/changes";

/** "23 more are in Needs review, and 12 more wait for your approval." */
export function inReviewWords({ in_review, waiting }: LeftOutForReview): string {
  const are = (n: number, words: string) => `${n.toLocaleString()} more ${words}`;
  const parts = [in_review && are(in_review, `${in_review === 1 ? "is" : "are"} in Needs review`), waiting && are(waiting, `${waiting === 1 ? "waits" : "wait"} for your approval`)].filter(Boolean);
  return parts.length ? `${parts.join(" and ")}.` : "";
}

export function InReviewNote({ filter, onShow, also }: { filter: Filter | null; onShow: () => void; /** Added after the words. */ also?: string }) {
  const [left, setLeft] = useState<{ key: string; counts: LeftOutForReview } | null>(null);
  const version = useLibraryVersion("photos", "albums");
  const key = JSON.stringify(filter);
  const off = !filter?.include_in_review;
  useEffect(() => {
    if (!off) return;
    let live = true;
    call("filters/get_review_counts", { filter: JSON.parse(key) as Filter | null })
      .then((counts) => live && setLeft({ key, counts }))
      .catch(() => live && setLeft(null)); // the photos themselves say what went wrong
    return () => {
      live = false;
    };
  }, [key, off, version]);
  const words = off && left?.key === key ? inReviewWords(left.counts) : "";
  if (!words) return null;
  const n = left!.counts.in_review + left!.counts.waiting;
  return (
    <span className="in-review-note">
      {words}
      {also && ` ${also}`}{" "}
      <button className="link" onClick={onShow}>
        Show {n === 1 ? "it" : "them"} too
      </button>
    </span>
  );
}
