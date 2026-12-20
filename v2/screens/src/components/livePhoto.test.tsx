/* Live Photos and moving pictures (CC-075): the LIVE badge, a video's length, press and hold to see it
   move, Space held or tapped, the large view's LIVE button, the converted copy for HEVC, and Export's
   Photo only / Photo and motion. */
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { VideoPlayback } from "../api/types";
import { ExportDialog } from "../export/ExportDialog";
import { NoticeProvider } from "../state/notices";
import { photoStore } from "../state/photoStore";
import type { Marks } from "../state/useMarks";
import { fakeEngine, photo, type FakeEngine } from "../test/fakeEngine";
import { LargeView } from "./LargeView";
import { LiveBadge, forgetPlayback, formatDuration, HOLD_MS, motionClipOf, spaceDown, stopLive } from "./livePhoto";
import { PhotoCell } from "./PhotoCell";
import { VideoPlayer } from "./VideoPlayer";

const marks: Marks = {
  toggleFavourite: async () => undefined,
  toggleRedX: async () => undefined,
  setRating: async () => undefined,
  setColour: async () => undefined,
};
const still = photo(1, { live_motion_id: 50, file_name: "IMG_0001.HEIC" });
const film = photo(2, { media_kind: "video", duration_seconds: 42.4, file_name: "IMG_0002.MOV" });
const orphan = photo(3, { media_kind: "video", duration_seconds: 2.1, motion_without_photo: true, file_name: "IMG_0009.MOV" });

const HEVC: VideoPlayback = {
  photo_id: 50, media_type: 'video/mp4; codecs="hvc1.1.6.L120.90, mp4a.40.2"', video_codec: "hevc", audio_codec: "aac",
  width: 1440, height: 1920, duration_seconds: 3, plays_in_app: false, can_convert: true,
  converted_media_type: 'video/mp4; codecs="avc1.42E01F, mp4a.40.2"',
};

let engine: FakeEngine;
beforeEach(() => {
  engine = fakeEngine(3);
  forgetPlayback();
  engine.on("images/get_video_playback", (p) => ({ ...HEVC, photo_id: p.photo_id }));
});
afterEach(() => {
  engine.restore();
  stopLive();
  vi.useRealTimers();
  vi.restoreAllMocks();
});

function cell(p = still) {
  return render(<PhotoCell photo={p} photoId={p.photo_id} size="medium" selected={false} focused={false} />);
}

describe("badges", () => {
  it("a video's length reads like a clock", () => {
    expect(formatDuration(42.4)).toBe("0:42");
    expect(formatDuration(725)).toBe("12:05");
    expect(formatDuration(3729)).toBe("1:02:09");
    expect(formatDuration(null)).toBeNull();
  });

  it("a Live Photo has the LIVE badge; a video shows ▶ and its length; a lone motion says its photo is missing", () => {
    cell();
    expect(screen.getByLabelText("Live Photo")).toHaveTextContent("LIVE");
    cell(film);
    expect(screen.getByLabelText("Video, 0:42")).toHaveTextContent("0:42");
    const { container } = cell(orphan);
    expect(container.querySelector(".cell")!.getAttribute("title")).toBe("Live Photo motion, photo not found");
  });
});

describe("the movement plays in place", () => {
  it("press and hold plays the converted copy of an HEVC motion; letting go stops it; it is not also a click", async () => {
    const click = vi.fn();
    const { container } = render(
      <PhotoCell photo={still} photoId={1} size="medium" selected={false} focused={false} onClick={click} />,
    );
    const c = container.querySelector(".cell")!;
    fireEvent.pointerDown(c, { button: 0 });
    await new Promise((r) => setTimeout(r, HOLD_MS + 50));
    await waitFor(() => expect(container.querySelector("video.live-motion")).not.toBeNull());
    expect(container.querySelector("video.live-motion")!.getAttribute("src")).toBe("/video/50/play/small");
    fireEvent.pointerUp(c);
    fireEvent.click(c);
    expect(click).not.toHaveBeenCalled();
    expect(container.querySelector("video.live-motion")).toBeNull();
  });

  it("a quick press is only a click", async () => {
    const click = vi.fn();
    const { container } = render(
      <PhotoCell photo={still} photoId={1} size="medium" selected={false} focused={false} onClick={click} />,
    );
    const c = container.querySelector(".cell")!;
    fireEvent.pointerDown(c, { button: 0 });
    fireEvent.pointerUp(c);
    fireEvent.click(c);
    expect(click).toHaveBeenCalledTimes(1);
    expect(container.querySelector("video.live-motion")).toBeNull();
  });

  it("Space: a tap opens the large view; held on a Live Photo it plays in place until let go", () => {
    vi.useFakeTimers();
    cell();
    expect(motionClipOf(1)).toBe(50);
    const open = vi.fn();
    spaceDown(1, new KeyboardEvent("keydown", { key: " " }), open);
    act(() => void window.dispatchEvent(new KeyboardEvent("keyup", { key: " " })));
    expect(open).toHaveBeenCalledTimes(1);
    spaceDown(1, new KeyboardEvent("keydown", { key: " " }), open);
    act(() => void vi.advanceTimersByTime(HOLD_MS + 10));
    act(() => void window.dispatchEvent(new KeyboardEvent("keyup", { key: " " })));
    expect(open).toHaveBeenCalledTimes(1);                       // held: it played, no large view
    spaceDown(2, new KeyboardEvent("keydown", { key: " " }), open);
    expect(open).toHaveBeenCalledTimes(2);                       // not a Live Photo: at once, as before
  });
});

describe("the large view and the player", () => {
  it("the large view's LIVE button plays the movement at full size", async () => {
    photoStore.put([still]);
    const { container } = render(
      <NoticeProvider>
        <LargeView ids={[1]} startId={1} marks={marks} onClose={() => undefined} onChanged={() => undefined} />
      </NoticeProvider>,
    );
    fireEvent.click(screen.getByRole("button", { name: /LIVE: play the movement/ }));
    await waitFor(() => expect(container.querySelector("video.large-live-motion")).not.toBeNull());
    expect(container.querySelector("video.large-live-motion")!.getAttribute("src")).toBe("/video/50/play/full");
  });

  it("an HEVC video plays from the converted copy, and an original that fails tries the copy before giving up", async () => {
    const { container } = render(<NoticeProvider><VideoPlayer photo={film} /></NoticeProvider>);
    await waitFor(() => expect(container.querySelector("video")!.getAttribute("src")).toBe("/video/2/play/full"));
    engine.on("images/get_video_playback", (p) => ({ ...HEVC, photo_id: p.photo_id, plays_in_app: true }));
    forgetPlayback();
    vi.spyOn(globalThis, "fetch").mockImplementation(async () => new Response("x", { status: 206 }));
    const other = render(<NoticeProvider><VideoPlayer photo={orphan} /></NoticeProvider>);
    const v = other.container.querySelector("video")!;
    expect(v.getAttribute("src")).toBe("/video/3");
    fireEvent.error(v);
    await waitFor(() => expect(other.container.querySelector("video")!.getAttribute("src")).toBe("/video/3/play/full"));
  });
});

describe("no video converter on this computer", () => {
  it("says what ffmpeg is and how to get it, and Check again plays the video once it is installed", async () => {
    let state = "not_found";
    engine.on("images/get_video_converter", () => ({ state, platform: "linux" }));
    engine.on("images/get_video_playback", (p) => ({ ...HEVC, photo_id: p.photo_id, can_convert: state === "ready" }));
    const { container } = render(<NoticeProvider><VideoPlayer photo={film} /></NoticeProvider>);
    expect(await screen.findByText("This video can't be played inside the app.")).toBeInTheDocument();
    const help = await screen.findByRole("note", { name: "Play it inside the app" });
    expect(help).toHaveTextContent("ffmpeg, a free video tool");
    expect(help).toHaveTextContent("sudo apt install ffmpeg");
    state = "ready";
    fireEvent.click(screen.getByRole("button", { name: "Check again" }));
    await waitFor(() => expect(container.querySelector("video")?.getAttribute("src")).toBe("/video/2/play/full"));
  });

  it("Settings › General says found or not found", async () => {
    const { GeneralPage } = await import("../settings/GeneralPage");
    engine.on("images/get_video_converter", () => ({ state: "not_found", platform: "windows" }));
    engine.on("settings/get_archive_settings", () => ({ organization_template: "{YYYY}/{MM}" }));
    engine.on("archive/get_filename_template", () => ({ template: "", placeholders: [] }));
    engine.on("settings/list_people", () => [{ person_id: 1, name: "Me", is_operator: true, created: "" }]);
    render(<NoticeProvider><GeneralPage /></NoticeProvider>);
    expect(await screen.findByText("Video converter: not found.")).toBeInTheDocument();
    expect(screen.getByRole("note", { name: "Play it inside the app" })).toHaveTextContent("winget install ffmpeg");
  });
});

describe("Export asks about Live Photos", () => {
  it("Photo only is the standard; Photo and motion sends motion", async () => {
    engine.on("checkout/get_sidecar_formats", () => ["xmp"]);
    engine.on("checkout/get_last_export", () => null);
    engine.on("checkout/preview_export", () => ({ photos: 1, files: 1, warnings: [], images: { copy: 1 }, notes: [], sample: [] }));
    engine.on("filters/list_photos", () => ({ items: [still], next_cursor: "", total: 1 }));
    engine.on("checkout/start_export", () => 9);
    render(
      <NoticeProvider>
        <ExportDialog photoIds={[1]} onClose={() => undefined} onShowCheckOuts={() => undefined} />
      </NoticeProvider>,
    );
    const only = await screen.findByRole("radio", { name: "Photo only" });
    expect(only).toBeChecked();
    fireEvent.click(screen.getByRole("radio", { name: "Photo and motion" }));
    expect(screen.getByText(/same name, so a phone or Apple Photos/)).toBeInTheDocument();
    fireEvent.change(screen.getByRole("textbox"), { target: { value: "/media/out" } });
    fireEvent.click(screen.getByRole("button", { name: /^Export 1 photo/ }));
    await waitFor(() => expect(engine.callsTo("checkout/start_export")[0]?.motion).toBe(true));
  });
});

describe("the LIVE badge's words", () => {
  it("say what works where it is: hold on a thumbnail, click on the large view's button", () => {
    const { rerender } = render(<LiveBadge />);
    expect(screen.getByLabelText("Live Photo").title).toMatch(/press and hold/);
    rerender(<LiveBadge big />);
    expect(screen.getByLabelText("Live Photo").title).toMatch(/click/);
    expect(screen.getByLabelText("Live Photo").title).not.toMatch(/hold/);
  });
});
