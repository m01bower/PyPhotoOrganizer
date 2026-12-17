/**
 * Album covers: each album's first photo (albums.list_album_photos, one photo), for the cover wall
 * and the album list. An album holding only albums shows the first photo of the albums inside it.
 */
import { Filter as FilterIcon, PanelTop } from "lucide-react";
import { useEffect, useState } from "react";
import { call, photoImage } from "../api/client";
import type { AlbumNode, ImageSize, PhotoSummary } from "../api/types";

export function useCovers(albums: AlbumNode[] | null): Map<number, PhotoSummary | null> {
  const [covers, setCovers] = useState<Map<number, PhotoSummary | null>>(new Map());
  const key = (albums ?? []).map((a) => `${a.album_id}:${a.photo_count}:${a.has_children}`).join(",");
  useEffect(() => {
    let live = true;
    if (!albums?.length) return;
    (async () => {
      const found = await Promise.all(
        albums.map((a) =>
          call("albums/list_album_photos", { album_id: a.album_id, include_sub_albums: a.photo_count === 0 && a.has_children, page_size: 1 })
            .then((p) => [a.album_id, p.items[0] ?? null] as const)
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
