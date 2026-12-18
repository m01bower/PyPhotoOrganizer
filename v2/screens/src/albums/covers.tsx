/**
 * Album covers, for the cover wall and the album list: the photo chosen with Set as album cover, or the
 * album's first photo when none is chosen or the chosen one has left the album or been deleted
 * (albums.get_album_cover, CC-062). An album holding only albums shows the first photo of the albums
 * inside it. `version` loads them again after a cover is set.
 */
import { Filter as FilterIcon, PanelTop } from "lucide-react";
import { useEffect, useState } from "react";
import { call, photoImage } from "../api/client";
import type { AlbumNode, ImageSize, PhotoSummary } from "../api/types";

export function useCovers(albums: AlbumNode[] | null, version = 0): Map<number, PhotoSummary | null> {
  const [covers, setCovers] = useState<Map<number, PhotoSummary | null>>(new Map());
  const key = `${version}|` + (albums ?? []).map((a) => `${a.album_id}:${a.photo_count}:${a.has_children}`).join(",");
  useEffect(() => {
    let live = true;
    if (!albums?.length) return;
    (async () => {
      const found = await Promise.all(
        albums.map((a) =>
          call("albums/get_album_cover", { album_id: a.album_id })
            .then((p) => [a.album_id, p] as const)
            .catch(() => [a.album_id, null] as const),
        ),
      );
      if (live) setCovers(new Map(found));
    })();
    return () => {
      live = false;
    };
    // the key says when the albums or their counts changed
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  return covers;
}

export function AlbumThumb({ photo, size = "small", big = false, smart = false }: { photo: PhotoSummary | null | undefined; size?: ImageSize; big?: boolean; smart?: boolean }) {
  return (
    <span className={`al-thumb${big ? " big" : ""}`}>
      {photo ? <img src={photoImage(photo, size)} alt="" loading="lazy" draggable={false} /> : smart ? <FilterIcon size={big ? 26 : 13} aria-hidden="true" /> : <PanelTop size={big ? 26 : 13} aria-hidden="true" />}
    </span>
  );
}
