/**
 * One photo in a grid or strip with its marks in the corners (Spec 7, Grid): review level top left,
 * favourite top right, ★N bottom left, colour label bottom right. The red X crosses the whole
 * photo and fades when pointed at. Badges keep a dark backing in both themes.
 */
import { memo, type MouseEvent } from "react";
import { photoImage } from "../api/client";
import type { ImageSize, PhotoSummary } from "../api/types";
import { StackBadge } from "../similar/StackBadge";

export const COLOUR_HEX: Record<string, string> = {
  Red: "#e5534b",
  Yellow: "#e3b341",
  Green: "#57ab5a",
  Blue: "#4a8fe0",
  Purple: "#a371f7",
};

interface Props {
  photo: PhotoSummary | undefined;
  photoId: number;
  size: ImageSize;
  selected: boolean;
  focused: boolean;
  showMarks?: boolean;
  onClick?: (id: number, e: MouseEvent) => void;
  onDoubleClick?: (id: number) => void;
  onContextMenu?: (id: number, e: MouseEvent) => void;
}

export function RedX() {
  return (
    <svg className="red-x" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
      <line x1="2" y1="2" x2="98" y2="98" />
      <line x1="98" y1="2" x2="2" y2="98" />
    </svg>
  );
}

export function LevelBadge({ level }: { level: number | null }) {
  if (!level || level < 2) return null;
  return (
    <span className={`badge level level-${level}`} title={`Review level ${level}`}>
      {level}
    </span>
  );
}

function PhotoCellImpl({ photo, photoId, size, selected, focused, showMarks = true, onClick, onDoubleClick, onContextMenu }: Props) {
  if (!photo) {
    return <div className="cell loading" aria-label="Loading photo" />;
  }
  const label = `${photo.file_name}${photo.rating ? `, ${photo.rating} stars` : ""}${photo.favourite ? ", favourite" : ""}${photo.red_x ? ", red X" : ""}`;
  return (
    <div
      className={`cell${selected ? " selected" : ""}${focused ? " focused" : ""}${photo.red_x ? " crossed" : ""}`}
      role="gridcell"
      aria-selected={selected}
      aria-label={label}
      data-photo-id={photoId}
      onClick={(e) => onClick?.(photoId, e)}
      onDoubleClick={() => onDoubleClick?.(photoId)}
      onContextMenu={(e) => onContextMenu?.(photoId, e)}
    >
      <img src={photoImage(photo, size)} alt="" loading="lazy" draggable={false} />
      {photo.red_x && <RedX />}
      {showMarks && (
        <>
          <div className="corner tl">
            {selected && <span className="badge check" aria-hidden="true">✓</span>}
            <LevelBadge level={photo.date_level} />
            {photo.media_kind === "video" && <span className="badge">▶</span>}
          </div>
          <div className="corner tr">{photo.favourite && <span className="badge heart" title="Favourite">♥</span>}</div>
          <div className="corner bl">{photo.rating > 0 && <span className="badge">★ {photo.rating}</span>}</div>
          <div className="corner br">
            <StackBadge photoId={photoId} />
            {photo.colour_label && (
              <span className="swatch" title={photo.colour_label} style={{ background: COLOUR_HEX[photo.colour_label] }} />
            )}
          </div>
        </>
      )}
    </div>
  );
}

export const PhotoCell = memo(PhotoCellImpl);
