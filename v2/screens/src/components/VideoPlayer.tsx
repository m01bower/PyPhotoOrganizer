/**
 * Plays a video (CC-070) with the normal controls: play and pause, the time bar to jump about,
 * volume, and full screen. The engine streams the video's own file (videoPath, with range requests,
 * so jumping is instant); nothing is converted.
 *
 * Not every video plays inside the app: Chromium on Linux often cannot decode HEVC (newer iPhone
 * videos), and AVI or WMV do not play at all. Such a video never shows a black box: the player says so
 * in plain words and offers "Open in my video player" (the desktop opens the archive copy with the
 * computer's own player, CC-056), or in a browser, "Download the video". A video whose disk is not
 * connected says that instead.
 */
import { Download, Film, Play } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { photoImage } from "../api/client";
import { videoPath, type PhotoSummary } from "../api/types";
import { useNotices } from "../state/notices";
import { openPhotoFile, photoFileOpener } from "./OpenFiles";
import "../viewer/viewer.css";

type Problem = { kind: "format" } | { kind: "file"; words: string };

/** What the engine said about the video's file, in plain words; null when the file is there. */
export async function videoFileProblem(photoId: number): Promise<string | null> {
  try {
    const r = await fetch(videoPath(photoId), { headers: { Range: "bytes=0-0" }, credentials: "same-origin" });
    if (r.ok) return null;
    const body = (await r.json().catch(() => null)) as { code?: string } | null;
    if (body?.code === "PRECONDITION_FAILED") return "This computer doesn't know where this video's disk is yet. Connect it, then find it in Settings › Disks.";
    if (body?.code === "EXTERNAL_FAILED") return "This video's file isn't there right now. Is its disk connected?";
    if (body?.code === "NOT_FOUND") return "This video's file is no longer kept.";
    return "The video could not be loaded. Try again.";
  } catch {
    return "The photo engine is not answering. Is it still running?";
  }
}

interface Props {
  photo: Pick<PhotoSummary, "photo_id" | "file_hash" | "thumbnail_version" | "file_name">;
  autoPlay?: boolean;
  /** Told the picture's size once known, so the view can fit it. */
  onSize?: (size: { w: number; h: number }) => void;
}

export function VideoPlayer({ photo, autoPlay = false, onSize }: Props) {
  const { notify } = useNotices();
  const [problem, setProblem] = useState<Problem | null>(null);
  const ref = useRef<HTMLVideoElement>(null);
  const id = photo.photo_id;

  useEffect(() => setProblem(null), [id]);

  const failed = useCallback(async () => {
    const words = await videoFileProblem(id);
    setProblem(words ? { kind: "file", words } : { kind: "format" });
  }, [id]);

  if (problem) {
    const opener = photoFileOpener();
    return (
      <div className="video-problem" role="note" data-state="cannot-play">
        <Film size={34} strokeWidth={1.6} aria-hidden="true" />
        {problem.kind === "file" ? (
          <strong>{problem.words}</strong>
        ) : (
          <>
            <strong>This video can't be played inside the app.</strong>
            <p>Its format (often HEVC, from newer iPhones) isn't supported here. Your computer's own video player can play it.</p>
            {opener ? (
              <button className="btn primary big" onClick={() => void openPhotoFile(id, "archive", "open", notify)}>
                <Play size={16} aria-hidden="true" /> Open in my video player
              </button>
            ) : (
              <a className="btn primary big" href={videoPath(id)} download={photo.file_name}>
                <Download size={16} aria-hidden="true" /> Download the video
              </a>
            )}
          </>
        )}
      </div>
    );
  }
  return (
    <video
      ref={ref}
      key={id}
      className="video-player"
      data-state="video"
      src={videoPath(id)}
      poster={photoImage(photo, "screen")}
      controls
      autoPlay={autoPlay}
      preload="metadata"
      playsInline
      aria-label={`Video: ${photo.file_name}`}
      onError={() => void failed()}
      onLoadedMetadata={(e) => {
        const v = e.currentTarget;
        // Sound but no picture: Chromium read the file but cannot decode its video (HEVC). Never a black box.
        if (!v.videoWidth || !v.videoHeight) {
          if (!v.paused) v.pause();
          void failed();
          return;
        }
        onSize?.({ w: v.videoWidth, h: v.videoHeight });
      }}
    />
  );
}
