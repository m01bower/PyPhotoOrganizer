/**
 * The album screens' line icons (Lucide, as on the boards): a hand-picked album is a framed
 * picture, a filter album a funnel, an album that only holds other albums a stack (Spec 7: "an
 * album that only holds other albums has a stack icon"). Pin, lock and export marks sit on the row.
 */
import { Copy, Filter, PanelTop } from "lucide-react";
import type { Membership } from "../api/types";

export const ICON_SIZE = 14;

export function AlbumIcon({ membership, size = ICON_SIZE }: { membership: Membership; size?: number }) {
  const Icon = membership === "filter" ? Filter : membership === "none" ? Copy : PanelTop;
  return <Icon size={size} strokeWidth={1.75} className="al-icon" aria-hidden="true" />;
}
