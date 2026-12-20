/**
 * Which of the map's own files are on this computer (CC-087), and the plain words when some are not. The world map
 * comes with the app (Spec 3, Map files), but a computer may not have it: without a word the map was an empty sheet.
 */
import { useEffect, useState } from "react";
import { Info } from "lucide-react";
import { call } from "../api/client";
import type { MapData } from "../api/types";
import { useLibraryVersion } from "../state/changes";

/** null until it is known (and with an engine that can't say): nothing is claimed then. */
export function useMapData(): MapData | null {
  const [data, setData] = useState<MapData | null>(null);
  const version = useLibraryVersion("storage");
  useEffect(() => {
    let live = true;
    call("places/get_map_data", {})
      .then((d) => live && setData(d))
      .catch(() => undefined);
    return () => {
      live = false;
    };
  }, [version]);
  return data;
}

export const NO_WORLD_TITLE = "The map picture is not on this computer";
export const NO_WORLD = "So there is no land, sea or town names here. Your photos still show where they were taken, as numbered bubbles.";
export const NO_NAMES = "The list of town and country names is not on this computer, so only places already in your photos can be found.";
export const NO_ADDING = "Areas can't be downloaded here yet: this copy of the app is missing the helper program for it.";

/** Over the map when its picture is missing. */
export function MapPictureNote() {
  const data = useMapData();
  if (!data || data.world_map) return null;
  return (
    <div className="map-picture-note" role="status">
      <Info size={18} aria-hidden="true" />
      <span>
        <strong>{NO_WORLD_TITLE}.</strong> {NO_WORLD}
      </span>
    </div>
  );
}
