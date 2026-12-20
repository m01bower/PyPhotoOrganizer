/**
 * Live Photos and every moving picture (CC-075).
 *
 * A Live Photo is the still with a small LIVE badge. Pressing and holding the mouse on it (about 0.3 s),
 * or holding Space on it in a grid, plays its motion in place; letting go stops it. A quick Space still
 * opens the large view, where a LIVE button plays it. A video shows its length on the thumbnail ("▶ 0:42").
 *
 * Which file plays: the original when this browser can play it (the engine says what the file holds; a
 * browser such as Safari is asked with canPlayType / MediaCapabilities), else a copy the engine converts
 * while it plays (H.264, kept in its memory only). If the original fails after all, the converted copy is
 * tried before anything is said.
 */
import { Play } from "lucide-react";
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { call } from "../api/client";
import { videoPath, videoPlayPath, type PhotoSummary, type VideoPlayback, type VideoSize } from "../api/types";

/** "0:42", "12:05", "1:02:09": a video's length as its thumbnail shows it. */
export function formatDuration(seconds: number | null | undefined): string | null {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds) || seconds < 0) return null;
  const total = Math.max(0, Math.round(seconds));
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = String(total % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${s}` : `${m}:${s}`;
}

// --- which file plays ------------------------------------------------------------------------

const playback = new Map<number, Promise<VideoPlayback | null>>();

/** What the engine says about a video's file (null when it cannot say: an older engine, no answer). */
export function videoPlayback(photoId: number): Promise<VideoPlayback | null> {
  let got = playback.get(photoId);
  if (!got) {
    got = call("images/get_video_playback", { photo_id: photoId }).catch(() => null);
    playback.set(photoId, got);
  }
  return got;
}

/** Forget what was learnt (tests). */
export function forgetPlayback(): void {
  playback.clear();
}

/** Whether this browser says it plays a file of this type; MediaCapabilities when it has it. */
export async function browserPlays(info: VideoPlayback): Promise<boolean> {
  if (info.plays_in_app) return true;
  if (typeof document === "undefined") return false;
  const probe = document.createElement("video");
  const answer = typeof probe.canPlayType === "function" ? probe.canPlayType(info.media_type) : "";
  if (!answer) return false;
  const caps = (navigator as Navigator & { mediaCapabilities?: MediaCapabilities }).mediaCapabilities;
  if (!caps || !info.width || !info.height) return answer === "probably";
  try {
    const r = await caps.decodingInfo({
      type: "file",
      video: { contentType: info.media_type, width: info.width, height: info.height, bitrate: 10_000_000, framerate: 30 },
    });
    return r.supported;
  } catch {
    return answer === "probably";
  }
}

export type Source = { src: string; converted: boolean } | { problem: "cannot-play" };

/** The address to play: the original when it plays here, else the converted copy, else a problem. */
export async function playableSource(photoId: number, size: VideoSize): Promise<Source> {
  const info = await videoPlayback(photoId);
  if (!info) return { src: videoPath(photoId), converted: false };
  if (await browserPlays(info)) return { src: videoPath(photoId), converted: false };
  if (info.can_convert) return { src: videoPlayPath(photoId, size), converted: true };
  return { problem: "cannot-play" };
}

/** After the original failed to play: the converted copy when the engine can make one. */
export async function convertedInstead(photoId: number, size: VideoSize): Promise<string | null> {
  const info = await videoPlayback(photoId);
  return info?.can_convert ? videoPlayPath(photoId, size) : null;
}

// --- which Live Photo is playing ----------------------------------------------------------------

const motionOf = new Map<number, number>();
let playing: number | null = null;
const listeners = new Set<() => void>();

function changed(): void {
  for (const l of listeners) l();
}

/** A grid cell says its photo is a Live Photo (and which clip), so Space can play it. */
export function rememberLive(photo: Pick<PhotoSummary, "photo_id" | "live_motion_id">): void {
  if (photo.live_motion_id) motionOf.set(photo.photo_id, photo.live_motion_id);
  else motionOf.delete(photo.photo_id);
}

export function motionClipOf(photoId: number | null | undefined): number | null {
  return photoId === null || photoId === undefined ? null : motionOf.get(photoId) ?? null;
}

export function playLive(photoId: number): void {
  if (playing === photoId) return;
  playing = photoId;
  changed();
}

export function stopLive(photoId?: number): void {
  if (playing === null || (photoId !== undefined && playing !== photoId)) return;
  playing = null;
  changed();
}

export function usePlayingLive(photoId: number): boolean {
  return useSyncExternalStore(
    (l) => {
      listeners.add(l);
      return () => listeners.delete(l);
    },
    () => playing === photoId,
  );
}

export const HOLD_MS = 300;

/**
 * Space on a grid: a quick press opens the large view as before; held on a Live Photo (HOLD_MS) it plays
 * the motion in place until Space is let go. Returns true when it took the key.
 */
export function spaceDown(photoId: number | null | undefined, e: KeyboardEvent, openLarge: () => void): void {
  if (e.repeat) return;
  if (!motionClipOf(photoId) || photoId === null || photoId === undefined) {
    openLarge();
    return;
  }
  let held = false;
  const timer = window.setTimeout(() => {
    held = true;
    playLive(photoId);
  }, HOLD_MS);
  const up = (u: KeyboardEvent) => {
    if (u.key !== " ") return;
    window.removeEventListener("keyup", up, true);
    window.clearTimeout(timer);
    if (held) stopLive(photoId);
    else openLarge();
  };
  window.addEventListener("keyup", up, true);
}

/** Press and hold the mouse on a Live Photo: its motion plays while held. Props for the cell. */
export function useHoldToPlay(photoId: number, live: boolean) {
  const timer = useRef<number | null>(null);
  const played = useRef(false);
  const clear = () => {
    if (timer.current !== null) window.clearTimeout(timer.current);
    timer.current = null;
  };
  useEffect(() => () => clear(), []);
  if (!live) return {};
  const end = () => {
    clear();
    stopLive(photoId);
  };
  return {
    onPointerDown: (e: React.PointerEvent) => {
      if ((e.button ?? 0) !== 0) return;      // the main button (or a touch) only
      played.current = false;
      clear();
      timer.current = window.setTimeout(() => {
        played.current = true;
        playLive(photoId);
      }, HOLD_MS);
    },
    onPointerUp: end,
    onPointerLeave: end,
    onPointerCancel: end,
    /** A hold that played is not also a click that chooses the photo. */
    onClickCapture: (e: React.MouseEvent) => {
      if (played.current) {
        played.current = false;
        e.stopPropagation();
        e.preventDefault();
      }
    },
  };
}

// --- the pieces on screen ------------------------------------------------------------------

/** The LIVE badge: a ring in a ring and the word, as on the iPhone. */
export function LiveBadge({ big = false }: { big?: boolean }) {
  return (
    <span className={`badge live${big ? " big" : ""}`} title={big ? "Live Photo: click to see it move" : "Live Photo: press and hold to see it move"} aria-label="Live Photo">
      <svg viewBox="0 0 16 16" width={big ? 16 : 11} height={big ? 16 : 11} aria-hidden="true">
        <circle cx="8" cy="8" r="2.4" fill="currentColor" />
        <circle cx="8" cy="8" r="4.6" fill="none" stroke="currentColor" strokeWidth="1.3" />
        <circle cx="8" cy="8" r="7" fill="none" stroke="currentColor" strokeWidth="1.1" strokeDasharray="1.2 1.6" />
      </svg>
      LIVE
    </span>
  );
}

/** A video's badge: ▶ and its length ("▶ 0:42"), or ▶ alone when the length is not known. */
export function VideoBadge({ seconds }: { seconds: number | null | undefined }) {
  const length = formatDuration(seconds);
  return (
    <span className="badge video-length" title={length ? `Video, ${length} long` : "Video"} aria-label={length ? `Video, ${length}` : "Video"}>
      <Play size={11} fill="currentColor" aria-hidden="true" />
      {length && <span>{length}</span>}
    </span>
  );
}

/**
 * A Live Photo's motion playing over its still, once, then the still again. size small in grids,
 * full in the large view. Plays with sound when the browser lets it, else silently.
 */
export function LiveMotion({ clipId, size, onEnded, className = "live-motion" }: { clipId: number; size: VideoSize; onEnded: () => void; className?: string }) {
  const [src, setSrc] = useState<string | null>(null);
  const ref = useRef<HTMLVideoElement>(null);
  const triedConverted = useRef(false);
  useEffect(() => {
    let live = true;
    triedConverted.current = false;
    void playableSource(clipId, size).then((s) => {
      if (!live) return;
      if ("problem" in s) onEnded();
      else {
        triedConverted.current = s.converted;
        setSrc(s.src);
      }
    });
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [clipId, size]);
  useEffect(() => {
    const v = ref.current;
    if (!v || !src) return;
    const p = typeof v.play === "function" ? v.play() : undefined;
    if (p && typeof p.catch === "function") {
      p.catch(() => {
        v.muted = true;                                           // the browser wants it silent: play it silent
        const again = v.play();
        if (again && typeof again.catch === "function") again.catch(() => undefined);
      });
    }
  }, [src]);
  if (!src) return null;
  const fallBack = async () => {
    if (triedConverted.current) return onEnded();
    triedConverted.current = true;
    const other = await convertedInstead(clipId, size);
    if (other) setSrc(other);
    else onEnded();
  };
  return (
    <video
      className={className}
      data-state="live-motion"
      src={src}
      autoPlay
      playsInline
      preload="auto"
      aria-label="Live Photo moving"
      onEnded={onEnded}
      onError={() => void fallBack()}
      onLoadedMetadata={(e) => {
        const v = e.currentTarget;
        if (!v.videoWidth || !v.videoHeight) void fallBack();       // sound, no picture (HEVC): the converted copy
      }}
      ref={ref}
    />
  );
}
