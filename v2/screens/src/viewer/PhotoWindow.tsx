/**
 * A photo in its own window (Spec 7, Preview: "a button to open it in its own window"; CC-070).
 *
 * The page at /?photo=<id>: the photo fitted to the window on a dark backdrop, its name and date at the
 * top. Click the photo, or Zoom, to see it at full size (drag the bars to look around); click again to
 * fit. Its stars, favourite, colour and red X show as they are in the main window. A video plays here with its controls (VideoPlayer). Esc closes the window. Nothing here changes
 * the photo.
 */
import { useTheme } from "../theme/useTheme";
import { COLOUR_HEX, RedX } from "../components/PhotoCell";
import { useLibraryVersion } from "../state/changes";
import { Heart, Maximize, Star, ZoomIn, ZoomOut } from "lucide-react";
import { useEffect, useState } from "react";
import { ApiCallError, call, photoImage } from "../api/client";
import type { PhotoDetail } from "../api/types";
import { photoDateWords } from "../components/IssuesBox";
import { VideoPlayer } from "../components/VideoPlayer";
import "./viewer.css";

export function PhotoWindow({ photoId }: { photoId: number }) {
  useTheme(); // follows Settings › Appearance in the main window
  const [detail, setDetail] = useState<PhotoDetail | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [full, setFull] = useState(false);
  /** The engine said the photo is gone: it is not asked for again (item 9b). */
  const [gone, setGone] = useState(false);

  const version = useLibraryVersion("photos");
  useEffect(() => {
    if (gone) return;
    let live = true;
    call("filters/get_photo", { photo_id: photoId })
      .then((d) => {
        if (!live) return;
        setDetail(d);
        setProblem(null); // brought back from Trash while this window was open
        document.title = `${d.title || d.summary.file_name} - PyPhotoOrganizer`;
      })
      .catch((e) => {
        if (!live) return;
        if (e instanceof ApiCallError && e.code === "NOT_FOUND") {
          setGone(true);
          setDetail(null);
          setProblem("This photo is no longer in your library.");
        } else setProblem(`This photo could not be shown. ${e instanceof ApiCallError ? e.plain : ""}`.trim());
      });
    return () => {
      live = false;
    };
  }, [photoId, version, gone]);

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
        {photo && (
          <span className="pw-marks" aria-label="Marks">
            {photo.rating > 0 && (
              <span title={`${photo.rating} stars`}>
                <Star size={16} fill="currentColor" aria-hidden="true" /> {photo.rating}
              </span>
            )}
            {photo.favourite && (
              <span title="Favourite" className="pw-heart">
                <Heart size={16} fill="currentColor" aria-hidden="true" /> Favourite
              </span>
            )}
            {photo.colour_label && <span className="swatch" title={photo.colour_label} style={{ background: COLOUR_HEX[photo.colour_label] }} />}
            {photo.red_x && <span className="pw-x">Red X</span>}
          </span>
        )}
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
          <>
          <img
            src={photoImage(photo, full ? "full" : "screen")}
            alt={photo.file_name}
            onClick={() => setFull((f) => !f)}
            title={full ? "Click to fit" : "Click to see full size"}
          />
          {photo.red_x && !full && <RedX />}
          </>
        )}
      </main>
    </div>
  );
}
