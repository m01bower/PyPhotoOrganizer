/**
 * One photo in a grid or strip with its marks in the corners (Spec 7, Grid): the tick, then an
 * orange warning sign for a photo with an issue, else its date level (2-5) while it waits for review, top left;
 * favourite top right, ★N bottom left, edited, stack and colour label bottom right. The red X sits over the
 * photo and fades in the grid when pointed at. Badges keep a dark backing in both themes.
 */
import { Check, FileWarning, Heart, Star, TriangleAlert } from "lucide-react";
import { memo, useEffect, useSyncExternalStore, type MouseEvent } from "react";
import { readShowTitles, subscribeShowTitles } from "../settings/appearance";
import { photoImage } from "../api/client";
import type { ImageSize, PhotoSummary } from "../api/types";
import { StackBadge } from "../similar/StackBadge";
import { CheckedOutBadge, EditedBadge } from "./Thumb";
import { LiveBadge, LiveMotion, VideoBadge, rememberLive, stopLive, useHoldToPlay, usePlayingLive } from "./livePhoto";

/** The note on a Live Photo's motion whose photo was never found (CC-075). */
export const MOTION_WITHOUT_PHOTO = "Live Photo motion, photo not found";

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
  /** The photo can be dragged onto an album or a folder (CC-073): the cell itself is the drag source, so the
   * picture under the pointer moves, never the whole grid. */
  draggable?: boolean;
}

/**
 * The red X of a photo marked for delete (D), the boards' look (DeleteMarked): a thick, rounded,
 * see-through red cross in the middle of the photo. The one mark for the grid, the strip, the large
 * view and every other window, so they cannot drift apart. It is drawn in a 100-unit square fitted
 * to the photo's shorter side, so its stroke grows with the photo: thin on a small thumbnail,
 * thick on the full screen.
 */
export const RED_X_SPAN = [20, 80] as const;
/** The stroke as a share of the photo's shorter side, in percent. */
export const RED_X_STROKE = 5.5;
/** The stroke in pixels the red X has on a photo box this size. */
export function redXStrokePx(width: number, height: number): number {
  return (Math.min(width, height) * RED_X_STROKE) / 100;
}

export function RedX() {
  const [a, b] = RED_X_SPAN;
  return (
    <svg className="red-x" viewBox="0 0 100 100" preserveAspectRatio="xMidYMid meet" aria-hidden="true" data-mark="red-x">
      <g>
        <line x1={a} y1={a} x2={b} y2={b} strokeWidth={RED_X_STROKE} />
        <line x1={b} y1={a} x2={a} y2={b} strokeWidth={RED_X_STROKE} />
      </g>
    </svg>
  );
}

/** The review levels' names, as the sidebar and the Dates section show them. */
export const LEVEL_NAMES: Record<number, string> = { 2: "Quick review", 3: "Not sure", 4: "Problems", 5: "No idea" };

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

/** The red mark of a file copied as it is, part of it damaged (CC-103): stays after Keep, as the file is still damaged. */
export function DamagedBadge() {
  return (
    <span className="badge damaged" title="Damaged file: part of it is missing or cannot be read" aria-label="Damaged file">
      <FileWarning size={12} strokeWidth={2.2} aria-hidden="true" />
    </span>
  );
}

/**
 * The review list a photo's date waits in (2 Quick review to 5 No idea), or null when its date is settled.
 * The engine's one definition (CC-068): an archived photo whose review is Pending, at level 2 to 5 (the
 * engine gives a waiting photo the review list's level, and a spot-check pick stays at level 1). A photo
 * accepted at import, or decided, waits nowhere, whatever its level; so does one waiting for import approval.
 */
export function waitingLevel(photo: PhotoSummary): number | null {
  if (photo.stage !== "archived" || photo.review_status !== "Pending") return null;
  const level = photo.date_level ?? 0;
  return level >= 2 && level <= 5 ? level : null;
}

/** Needs a date (CC-068): waiting with nothing usable that says when (No idea, level 5). */
export const NEEDS_A_DATE_LEVEL = 5;

/** Titles under photos (View › Titles, CC-071), the same in every grid. */
export function useShowTitles(): boolean {
  return useSyncExternalStore(subscribeShowTitles, readShowTitles);
}

function PhotoCellImpl({ photo, photoId, size, selected, focused, showMarks = true, onClick, onDoubleClick, onContextMenu, draggable = false }: Props) {
  const showTitles = useShowTitles();
  const clip = photo?.live_motion_id ?? null;
  const hold = useHoldToPlay(photoId, clip !== null);       // press and hold a Live Photo: it moves (CC-075)
  const moving = usePlayingLive(photoId) && clip !== null;
  useEffect(() => {
    if (photo) rememberLive(photo);
  }, [photo]);
  if (!photo) {
    return <div className="cell loading" aria-label="Loading photo" />;
  }
  const title = showTitles && photo.title ? photo.title : null;
  const label = `${photo.title ? `${photo.title}, ` : ""}${photo.file_name}${clip ? ", Live Photo" : ""}${photo.motion_without_photo ? `, ${MOTION_WITHOUT_PHOTO}` : ""}${photo.rating ? `, ${photo.rating} stars` : ""}${photo.favourite ? ", favourite" : ""}${photo.red_x ? ", red X" : ""}${photo.damaged ? ", damaged file" : ""}`;
  return (
    <div
      className={`cell${selected ? " selected" : ""}${focused ? " focused" : ""}${photo.red_x ? " crossed" : ""}${title ? " titled" : ""}`}
      role="gridcell"
      aria-selected={selected}
      aria-label={label}
      data-photo-id={photoId}
      draggable={draggable || undefined}
      onClick={(e) => onClick?.(photoId, e)}
      onDoubleClick={() => onDoubleClick?.(photoId)}
      onContextMenu={(e) => onContextMenu?.(photoId, e)}
      title={photo.motion_without_photo ? MOTION_WITHOUT_PHOTO : undefined}
      {...hold}
    >
      <img src={photoImage(photo, size)} alt="" loading="lazy" draggable={false} />
      {moving && clip !== null && <LiveMotion clipId={clip} size="small" onEnded={() => stopLive(photoId)} />}
      {photo.red_x && <RedX />}
      {title && (
        <div className="cell-title" title={title}>
          {title}
        </div>
      )}
      {showMarks && (
        <>
          <div className="corner tl">
            {selected && (
              <span className="badge check" aria-hidden="true">
                <Check size={12} strokeWidth={3} />
              </span>
            )}
            {photo.has_issue ? <IssueBadge /> : <LevelBadge level={waitingLevel(photo)} />}
            {photo.damaged && <DamagedBadge />}
            {photo.media_kind === "video" && <VideoBadge seconds={photo.duration_seconds} />}
            {clip !== null && <LiveBadge />}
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
            <CheckedOutBadge photo={photo} />
            <EditedBadge photo={photo} />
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
