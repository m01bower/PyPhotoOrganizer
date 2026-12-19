/**
 * The video converter (CC-075): the computer's own ffmpeg, never bundled. Without it, videos the app's player
 * cannot play (HEVC from newer iPhones, AVI, WMV) open in the computer's own video player; this says what
 * ffmpeg is and how to get it on this computer. Once installed, "Check again" finds it: no restart.
 * Used by the video player and by Settings › General.
 */
import { useCallback, useEffect, useState } from "react";
import { call } from "../api/client";
import type { VideoConverter } from "../api/types";

/** The engine's answer, and recheck() to ask again (after installing ffmpeg). null while asking. */
export function useVideoConverter(): { converter: VideoConverter | null; recheck: () => Promise<VideoConverter | null> } {
  const [converter, setConverter] = useState<VideoConverter | null>(null);
  const recheck = useCallback(async () => {
    const got = await call("images/get_video_converter", {}).catch(() => null);
    setConverter(got);
    return got;
  }, []);
  useEffect(() => {
    void recheck();
  }, [recheck]);
  return { converter, recheck };
}

/** How to get ffmpeg, in the words for the computer the engine runs on. */
export const GET_FFMPEG: Record<VideoConverter["platform"], string> = {
  linux: "Install ffmpeg from your Software app, or type: sudo apt install ffmpeg",
  windows: "Type in a terminal: winget install ffmpeg, or download it from ffmpeg.org.",
  mac: "Type in Terminal: brew install ffmpeg, or download it from ffmpeg.org.",
  other: "Download it from ffmpeg.org.",
};

/** "Video converter: found / not found", in plain words. */
export function converterWords(c: VideoConverter): string {
  if (c.state === "ready") return "Video converter: found. Every video plays inside the app.";
  if (c.state === "not_found") return "Video converter: not found.";
  return "Video converter: found, but it can't convert these videos. Install the full ffmpeg.";
}

/** "Play it inside the app": what ffmpeg is and how to get it, with Check again. Nothing when it is ready. */
export function ConverterHelp({ converter, onRecheck }: { converter: VideoConverter | null; onRecheck: () => void }) {
  if (!converter || converter.state === "ready") return null;
  return (
    <div className="converter-help" role="note" aria-label="Play it inside the app">
      <strong>Play it inside the app</strong>
      <p>
        The app needs ffmpeg, a free video tool, to play these videos. {GET_FFMPEG[converter.platform]}
      </p>
      <p>After installing it, click Check again. There is no need to restart the app.</p>
      <button className="btn" onClick={onRecheck}>Check again</button>
    </div>
  );
}
