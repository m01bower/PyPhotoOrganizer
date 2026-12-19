/**
 * A photo in its own window (Spec 7, Preview: "a button to open it in its own window"; CC-070).
 *
 * The page at /?photo=<id>: the photo fitted to the window on a dark backdrop, its name and date at the
 * top. Click the photo, or Zoom, to see it at full size (drag the bars to look around); click again to
 * fit. A video plays here with its controls (VideoPlayer). Esc closes the window. Nothing here changes
 * the photo.
 */
import { Maximize, ZoomIn, ZoomOut } from "lucide-react";
import { useEffect, useState } from "react";
import { ApiCallError, call, photoImage } from "../api/client";
import type { PhotoDetail } from "../api/types";
import { photoDateWords } from "../components/IssuesBox";
import { VideoPlayer } from "../components/VideoPlayer";
import "./viewer.css";

export function PhotoWindow({ photoId }: { photoId: number }) {
  const [detail, setDetail] = useState<PhotoDetail | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [full, setFull] = useState(false);

  useEffect(() => {
    let live = true;
    call("filters/get_photo", { photo_id: photoId })
      .then((d) => {
        if (!live) return;
        setDetail(d);
        document.title = `${d.title || d.summary.file_name} - PyPhotoOrganizer`;
      })
      .catch((e) => live && setProblem(e instanceof ApiCallError && e.code === "NOT_FOUND" ? "This photo is no longer in the library." : `This photo could not be shown. ${e instanceof ApiCallError ? e.plain : ""}`.trim()));
    return () => {
      live = false;
    };
  }, [photoId]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !document.fullscreenElement) window.close();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const photo = detail?.summary;
  const video = photo?.media_kind === "video";
  const state = problem ? "problem" : !photo ? "loading" : video ? "video" : full ? "full" : "fit";
  return (
    <div className="photo-window" data-state={state}>
      <header className="pw-head">
        <strong className="pw-name" title={photo?.file_name}>
          {detail?.title || photo?.file_name || "Loading…"}
        </strong>
        {photo && <span className="muted">{photoDateWords(photo)}</span>}
        <span className="spacer" />
        {photo && !video && (
          <button className="btn" onClick={() => setFull((f) => !f)} aria-pressed={full} title={full ? "Fit the photo to the window" : "See it at full size"}>
            {full ? <ZoomOut size={16} aria-hidden="true" /> : <ZoomIn size={16} aria-hidden="true" />} {full ? "Fit" : "Full size"}
          </button>
        )}
        <button
          className="btn"
          title="Fill the screen (Esc to leave)"
          onClick={() => void document.documentElement.requestFullscreen?.().catch(() => undefined)}
        >
          <Maximize size={16} aria-hidden="true" /> Full screen
        </button>
        <button className="btn" onClick={() => window.close()} title="Close this window (Esc)">
          Close
        </button>
      </header>
      <main className={`pw-stage${full ? " full" : ""}`}>
        {problem ? (
          <p className="pw-problem" role="alert">
            {problem}
          </p>
        ) : !photo ? (
          <p className="muted">Loading…</p>
        ) : video ? (
          <VideoPlayer photo={photo} autoPlay />
        ) : (
          <img
            src={photoImage(photo, full ? "full" : "screen")}
            alt={photo.file_name}
            onClick={() => setFull((f) => !f)}
            title={full ? "Click to fit" : "Click to see full size"}
          />
        )}
      </main>
    </div>
  );
}
