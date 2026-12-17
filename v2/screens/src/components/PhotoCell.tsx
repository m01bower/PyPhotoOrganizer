/**
 * One photo in a grid or strip with its marks in the corners (Spec 7, Grid): the tick, the review
 * level (or an orange warning sign for a photo with an issue and no level waiting) top left,
 * favourite top right, ★N bottom left, edited, stack and colour label bottom right. The red X crosses the whole
 * photo and fades when pointed at. Badges keep a dark backing in both themes.
 */
import { Check, Heart, Pencil, Play, Star, TriangleAlert } from "lucide-react";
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

/** The review levels' names, as the sidebar and the Dates section show them. */
export const LEVEL_NAMES: Record<number, string> = { 2: "Quick review", 3: "Needs review", 4: "Problems", 5: "No idea" };

export function LevelBadge({ level }: { level: number | null }) {
  if (!level || level < 2) return null;
  return (
    <span className={`badge level level-${level}`} title={`Date: ${LEVEL_NAMES[level] ?? `level ${level}`}`}>
      {level}
    </span>
  );
}

/** The orange warning sign of a photo with an issue (Spec 7, Grid). */
export function IssueBadge({ big = false }: { big?: boolean }) {
  return (
    <span className="badge warn" title="This photo has an issue to fix" aria-label="Has an issue">
      <TriangleAlert size={big ? 20 : 12} strokeWidth={2.2} aria-hidden="true" />
    </span>
  );
}

/** A level waits for review only while the photo's date is Pending (or not yet reviewed). */
export function waitingLevel(photo: PhotoSummary): number | null {
  if (!photo.date_level || photo.date_level < 2) return null;
  return photo.review_status === null || photo.review_status === "Pending" ? photo.date_level : null;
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
            {selected && (
              <span className="badge check" aria-hidden="true">
                <Check size={12} strokeWidth={3} />
              </span>
            )}
            {waitingLevel(photo) ? <LevelBadge level={waitingLevel(photo)} /> : photo.has_issue && <IssueBadge />}
            {photo.media_kind === "video" && (
              <span className="badge" title="Video">
                <Play size={11} fill="currentColor" aria-hidden="true" />
              </span>
            )}
          </div>
          <div className="corner tr">
            {photo.favourite && (
              <span className="badge heart" title="Favourite">
                <Heart size={12} fill="currentColor" aria-hidden="true" />
              </span>
            )}
          </div>
          <div className="corner bl">
            {photo.rating > 0 && (
              <span className="badge rating" title={`${photo.rating} stars`}>
                <Star size={10} fill="currentColor" aria-hidden="true" /> {photo.rating}
              </span>
            )}
          </div>
          <div className="corner br">
            {photo.is_edited && (
              <span className="badge" title="Edited">
                <Pencil size={11} aria-hidden="true" />
              </span>
            )}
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
