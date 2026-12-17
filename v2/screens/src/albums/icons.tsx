/**
 * The album screens' line icons (Lucide, as on the mockup): a hand-picked album is a framed picture,
 * a smart album a funnel. Pin, lock and export marks sit on the row.
 */
import { Filter, PanelTop } from "lucide-react";
import type { Membership } from "../api/types";

export const ICON_SIZE = 14;

export function AlbumIcon({ membership, size = ICON_SIZE }: { membership: Membership; size?: number }) {
  const Icon = membership === "filter" ? Filter : PanelTop;
  return <Icon size={size} strokeWidth={1.75} className="al-icon" aria-hidden="true" />;
}

/** "Hand-picked" or "Smart", as the album list and covers say it. */
export const KIND_WORDS: Record<Membership, string> = { hand_picked: "Hand-picked", filter: "Smart" };
