/**
 * Photo Review's hook into the album screens (D-44): the Albums tab (cover wall, album view, new
 * albums and smart albums), Add to album… (key A, right-click and the selection bar), and the filter
 * bar's Save as smart album. After a change the grid and the sidebar's Albums section are reloaded.
 * tabOpen and close() let the top bar show and leave the Albums tab. A smart album's Open in Photos
 * puts its rules into the Photos filter bar; Save as smart album then also offers to update them.
 */
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { isEmptyFilter } from "../api/filters";
import type { AlbumDetail, Filter } from "../api/types";
import type { PhotoActions } from "../components/usePhotoGridControls";
import { useNotices } from "../state/notices";
import type { Selection } from "../state/selection";
import { AddToAlbum } from "./AddToAlbum";
import { AlbumsTab, type AlbumsStart } from "./AlbumsTab";
import { SaveSmartAlbum } from "./SaveSmartAlbum";
import "./albums.css";

type Shown = null | { kind: "tab"; start: AlbumsStart; photos: Filter | null } | { kind: "add"; ids: number[] };

export function useAlbumScreens({ selectedIds, filter, title, onChanged, onOpenLarge, onShowInPhotos, tabTools, actions, refreshToken, onSelection }: {
  selectedIds: number[];
  /** Photo Review's photo screens, for the photos inside an album (right-click, selection bar, keys). */
  actions?: PhotoActions;
  /** Changes after any change to photos: the album's photos and count load again. */
  refreshToken?: number;
  /** The selection in the album's photos (null when no album's photos are shown). */
  onSelection?: (s: Selection | null) => void;
  /** The filter in use in Photos (sidebar node and filter bar together); null when every photo is shown. */
  filter: Filter | null;
  /** The Photos grid's title now, to know whether its bar still holds an album's rules. */
  title: string;
  onChanged: () => void;
  onOpenLarge: (ids: number[], start: number, back?: (last: number) => void) => void;
  /** Open in Photos: show these photos in the Photos grid under this title, with the filter on the bar. */
  onShowInPhotos: (filter: Filter, title: string) => void;
  /** Buttons for the cover wall's top line (Export to a photo frame…). */
  tabTools?: ReactNode;
}): {
  /** Open the Albums tab: the cover wall, or straight to a new album or smart album. */
  openTab: (start?: AlbumsStart) => void;
  addToAlbum: () => void;
  /** What Save as smart album shows under the filter bar's button. */
  saveAs: (close: () => void) => ReactNode;
  tabOpen: boolean;
  close: () => void;
  element: ReactNode;
} {
  const { notify } = useNotices();
  const [shown, setShown] = useState<Shown>(null);
  /** The smart album whose rules Open in Photos put on the bar, under its title. */
  const [fromAlbum, setFromAlbum] = useState<{ id: number; name: string } | null>(null);
  const latest = useRef({ selectedIds, filter });
  latest.current = { selectedIds, filter };

  const openTab = useCallback((start: AlbumsStart = { kind: "wall" }) => {
    const f = latest.current.filter;
    setShown({ kind: "tab", start, photos: isEmptyFilter(f) ? null : f });
  }, []);
  const addToAlbum = useCallback(() => {
    const ids = latest.current.selectedIds;
    if (!ids.length) {
      notify("Choose photos first: click one in the grid, or Ctrl+A for all. Then A adds them to an album.");
      return;
    }
    setShown({ kind: "add", ids });
  }, [notify]);

  // While Add to album is open its keys stay in it, so Photo Review's keys (D, F, 1–5…) do not reach the grid.
  const dialogOpen = shown?.kind === "add";
  useEffect(() => {
    if (!dialogOpen) return;
    const stop = (e: KeyboardEvent) => e.stopPropagation();
    document.addEventListener("keydown", stop);
    return () => document.removeEventListener("keydown", stop);
  }, [dialogOpen]);

  const from = fromAlbum && fromAlbum.name === title ? fromAlbum : null;
  const saveAs = (close: () => void) => (
    <SaveSmartAlbum
      filter={isEmptyFilter(filter) ? null : filter}
      fromAlbum={from}
      onClose={close}
      onMade={(a: AlbumDetail) => {
        if (from && a.album_id === from.id) setFromAlbum({ id: a.album_id, name: a.name });
        onChanged();
      }}
    />
  );

  const close = () => setShown(null);
  const element =
    shown?.kind === "tab" ? (
      <AlbumsTab
        start={shown.start}
        photosFilter={shown.photos}
        onChanged={onChanged}
        onOpenLarge={onOpenLarge}
        tools={tabTools}
        actions={actions}
        refreshToken={refreshToken}
        onSelection={onSelection}
        onOpenInPhotos={(album, f) => {
          setFromAlbum(album.membership === "filter" ? { id: album.album_id, name: album.name } : null);
          setShown(null);
          onShowInPhotos(f, album.name);
        }}
      />
    ) : shown?.kind === "add" ? (
      <AddToAlbum ids={shown.ids} onClose={close} onDone={onChanged} />
    ) : null;

  return { openTab, addToAlbum, saveAs, tabOpen: shown?.kind === "tab", close, element };
}
