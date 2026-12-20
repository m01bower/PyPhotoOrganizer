/** A photo's place as words: "Siena, Tuscany, Italy", or for a position whose place name is not known "On the map (43.318, 11.331)"; null
 * when it has no place. (The position alone used to read "Blank" in Compare and "No location" in the details.) */
import type { PlaceInfo } from "./types";

export function placeWords(p: PlaceInfo | null): string | null {
  if (!p) return null;
  const named = [p.city, p.region, p.country].filter(Boolean).join(", ");
  if (named) return named;
  return p.latitude !== null && p.longitude !== null ? `On the map (${p.latitude.toFixed(3)}, ${p.longitude.toFixed(3)})` : null;
}
