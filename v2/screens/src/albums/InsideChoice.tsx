/**
 * "Inside": what an album sits in, as one drop-down (the mockup's right panel and Save as smart
 * album). "No parent, top level" first, then every album it may go into, indented by depth. A
 * hand-picked album cannot sit in a smart album, and no album can sit in itself or its own branch,
 * so those are left out.
 */
import type { AlbumNode } from "../api/types";
import { isWithin } from "./tree";

export const TOP_LEVEL = "No parent, top level";

export function InsideChoice({ albums, value, onChange, smart, self = null, label = "Inside" }: {
  albums: AlbumNode[];
  value: number | null;
  onChange: (parent: number | null) => void;
  /** The album being placed is a smart album (smart albums may go in any album). */
  smart: boolean;
  /** The album being moved, when it exists. */
  self?: number | null;
  label?: string;
}) {
  const options = albums.filter((a) => (smart || a.membership !== "filter") && (self === null || !isWithin(albums, a.album_id, self)));
  return (
    <label className="al-field al-inside">
      <span>{label}</span>
      <select className="input wide" aria-label={label} value={value === null ? "" : String(value)} onChange={(e) => onChange(e.target.value === "" ? null : Number(e.target.value))}>
        <option value="">{TOP_LEVEL}</option>
        {options.map((a) => (
          <option key={a.album_id} value={a.album_id}>
            {"  ".repeat(Math.max(0, a.path.length - 1))}
            {a.name}
          </option>
        ))}
      </select>
    </label>
  );
}
