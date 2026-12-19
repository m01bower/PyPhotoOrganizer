/**
 * The map window: the map, Location review and Map storage, opened from Photo Review
 * (the sidebar's Map: every photo; View › Map, M: the photos shown now; Actions › Location review).
 * × closes it and returns to Photo Review.
 */
import { useState } from "react";
import type { MapBounds } from "../api/types";
import type { GridSize } from "../components/PhotoGrid";
import type { Marks } from "../state/useMarks";
import { LocationReview } from "./LocationReview";
import "./map.css";
import { MapStorage } from "./MapStorage";
import { MapView } from "./MapView";

export type MapScreen = "map" | "review";

interface Props {
  start: MapScreen;
  query?: Record<string, unknown> | null;
  /** The name of the photos query finds ("Needs a date", an album), said above the map. */
  scopeTitle?: string;
  onUseArea?: (bounds: MapBounds) => void;
  onOpenPhotos?: (ids: number[], start: number, back?: (last: number) => void) => void;
  size?: GridSize;
  showMarks?: boolean;
  marks?: Marks;
  onDeleteMarked?: (ids: number[]) => void;
  onClose: () => void;
}

export function MapWindow({ start, query, scopeTitle, onUseArea, onOpenPhotos, size, showMarks, marks, onDeleteMarked, onClose }: Props) {
  const [screen, setScreen] = useState<MapScreen>(start);
  const [storage, setStorage] = useState(false);
  const [visible, setVisible] = useState<MapBounds | null>(null);
  return (
    <div className="map-overlay">
      {screen === "map" ? (
        <MapView
          query={query}
          scopeTitle={scopeTitle}
          onLocationReview={() => setScreen("review")}
          onMapStorage={() => setStorage(true)}
          onUseArea={onUseArea}
          onOpenPhotos={onOpenPhotos}
          size={size}
          showMarks={showMarks}
          marks={marks}
          onDeleteMarked={onDeleteMarked}
          onClose={onClose}
          onView={setVisible}
        />
      ) : (
        <LocationReview onBack={() => setScreen("map")} onClose={onClose} />
      )}
      {storage && <MapStorage visible={visible} onClose={() => setStorage(false)} />}
    </div>
  );
}
