/* Videos play, and Open in its own window opens one (CC-070). */
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { signalChange } from "../state/changes";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { LargeView } from "../components/LargeView";
import { VideoPlayer } from "../components/VideoPlayer";
import { DetailsPanel } from "../components/DetailsPanel";
import { NoticeProvider } from "../state/notices";
import { photoStore } from "../state/photoStore";
import type { Marks } from "../state/useMarks";
import { FakeError, detail, fakeEngine, photo, type FakeEngine } from "../test/fakeEngine";
import { openOwnWindow, ownWindowPath, ownWindowPhoto } from "./ownWindow";
import { PhotoWindow } from "./PhotoWindow";

const marks: Marks = {
  toggleFavourite: async () => undefined,
  toggleRedX: async () => undefined,
  setRating: async () => undefined,
  setColour: async () => undefined,
};
const clip = photo(7, { media_kind: "video", file_name: "IMG_0007.MOV" });

type Bridge = { openPhotoWindow?: ReturnType<typeof vi.fn>; openPhotoFile?: ReturnType<typeof vi.fn> };
function desktop(bridge: Bridge | null): void {
  if (bridge) (window as unknown as { pyphotoDesktop: Bridge }).pyphotoDesktop = bridge;
  else delete (window as unknown as { pyphotoDesktop?: Bridge }).pyphotoDesktop;
}

/** The engine's answer to the player's check of the file (GET /video/<id> with Range bytes=0-0). */
function videoAnswer(status: number, body: unknown = null) {
  return vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
    if (String(input).startsWith("/video/")) return new Response(body ? JSON.stringify(body) : "x", { status });
    throw new Error(`unexpected fetch ${String(input)}`);
  });
}

let engine: FakeEngine;
beforeEach(() => {
  engine = fakeEngine(3);
  photoStore.put([clip]);
  engine.on("filters/get_photo", (p) => detail(p.photo_id === 7 ? clip : photo(p.photo_id as number)));
});
afterEach(() => {
  engine.restore();
  desktop(null);
  vi.restoreAllMocks();
  window.history.replaceState(null, "", "/");
});

describe("a video plays with its controls", () => {
  it("is a video element streaming from the engine, with the controls and its frame as the poster", () => {
    const { container } = render(<NoticeProvider><VideoPlayer photo={clip} /></NoticeProvider>);
    const v = container.querySelector("video")!;
    expect(v.getAttribute("src")).toBe("/video/7");
    expect(v.hasAttribute("controls")).toBe(true);
    expect(v.getAttribute("poster")).toBe("/img/7/hash7/1/screen");
  });

  it("a video the app cannot decode is never a black box: it says so and opens in the computer's own player", async () => {
    const openPhotoFile = vi.fn(async () => ({ ok: true }));
    desktop({ openPhotoFile });
    engine.on("archive/get_photo_files", () => ({
      photo_id: 7, copy_place: "archive",
      copy: { path: "/media/a/2019/IMG_0007.MOV", folder: "/media/a/2019", exists: true, root: "/media/a", disk_name: "Archive" },
      original: { path: null, folder: null, exists: false, root: null, disk_name: null },
    }));
    videoAnswer(206);
    const { container } = render(<NoticeProvider><VideoPlayer photo={clip} /></NoticeProvider>);
    // HEVC on Linux: Chromium reads the file (sound) but has no picture
    fireEvent.loadedMetadata(container.querySelector("video")!);
    expect(await screen.findByText("This video can't be played inside the app.")).toBeInTheDocument();
    expect(container.querySelector("video")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Open in my video player/ }));
    await waitFor(() => expect(openPhotoFile).toHaveBeenCalledWith({ photoId: 7, which: "archive", how: "open" }));
  });

  it("a file that will not load says why: its disk is not connected", async () => {
    videoAnswer(502, { code: "EXTERNAL_FAILED", message: "the video file is not there now; is its disk connected?", details: {} });
    const { container } = render(<NoticeProvider><VideoPlayer photo={clip} /></NoticeProvider>);
    fireEvent.error(container.querySelector("video")!);
    expect(await screen.findByText("This video's file isn't there right now. Is its disk connected?")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Open in my video player/ })).toBeNull();
  });

  it("in a browser, a video that cannot play here can be downloaded instead", async () => {
    videoAnswer(206);
    const { container } = render(<NoticeProvider><VideoPlayer photo={clip} /></NoticeProvider>);
    fireEvent.error(container.querySelector("video")!);
    const link = await screen.findByRole("link", { name: /Download the video/ });
    expect(link.getAttribute("href")).toBe("/video/7");
  });

  it("the large view plays a video, and Space and the arrows stay the player's", async () => {
    const closed = vi.fn();
    const { container } = render(
      <NoticeProvider>
        <LargeView ids={[7]} startId={7} marks={marks} onClose={closed} onChanged={() => undefined} />
      </NoticeProvider>,
    );
    const v = await waitFor(() => {
      const el = container.querySelector(".large-photo video");
      expect(el).not.toBeNull();
      return el as HTMLVideoElement;
    });
    expect(container.querySelector(".large-photo img:not(.thumb)")).toBeNull();
    fireEvent.keyDown(v, { key: " " });
    expect(closed).not.toHaveBeenCalled();
    fireEvent.keyDown(v, { key: "Escape" });
    expect(closed).toHaveBeenCalledWith(7);
  });
});

describe("Moving between photos in the large view (CC-097)", () => {
  it("Left and Right move to the previous and next photo; Up and Down do nothing", async () => {
    photoStore.put([photo(1), photo(2), photo(3)]);
    const closed = vi.fn();
    const { container } = render(
      <NoticeProvider>
        <LargeView ids={[1, 2, 3]} startId={2} marks={marks} onClose={closed} onChanged={() => undefined} />
      </NoticeProvider>,
    );
    await waitFor(() => expect(container.querySelector(".large-view")).not.toBeNull());
    const where = () => {
      fireEvent.keyDown(window, { key: "Escape" });
      return closed.mock.calls.at(-1)?.[0];
    };
    fireEvent.keyDown(window, { key: "ArrowDown" });
    expect(where()).toBe(2);
    fireEvent.keyDown(window, { key: "ArrowUp" });
    expect(where()).toBe(2);
    fireEvent.keyDown(window, { key: "ArrowRight" });
    expect(where()).toBe(3);
    fireEvent.keyDown(window, { key: "ArrowLeft" });
    fireEvent.keyDown(window, { key: "ArrowLeft" });
    expect(where()).toBe(1);
  });
});

describe("Open in its own window", () => {
  it("asks the desktop for a window on one photo (a link could not open one there)", async () => {
    const openPhotoWindow = vi.fn(async () => ({ ok: true }));
    desktop({ openPhotoWindow });
    render(
      <NoticeProvider>
        <LargeView ids={[7]} startId={7} marks={marks} onClose={() => undefined} onChanged={() => undefined} />
      </NoticeProvider>,
    );
    const button = await screen.findByRole("button", { name: "Open in its own window" });
    expect(button.tagName).toBe("BUTTON");
    fireEvent.click(button);
    await waitFor(() => expect(openPhotoWindow).toHaveBeenCalledWith(7));
  });

  it("the details panel's preview button does the same", async () => {
    const openPhotoWindow = vi.fn(async () => ({ ok: true }));
    desktop({ openPhotoWindow });
    photoStore.put([photo(2)]);
    render(
      <NoticeProvider>
        <DetailsPanel ids={[2]} focus={2} marks={marks} onNextIssue={() => undefined} onChanged={() => undefined} onOpenLarge={() => undefined} />
      </NoticeProvider>,
    );
    fireEvent.click(await screen.findByRole("button", { name: "Open in its own window" }));
    await waitFor(() => expect(openPhotoWindow).toHaveBeenCalledWith(2));
  });

  it("says so when the desktop could not open it, and opens a tab in a browser", async () => {
    const notify = vi.fn();
    desktop({ openPhotoWindow: vi.fn(async () => ({ ok: false, reason: "refused" })) });
    expect(await openOwnWindow(3, notify)).toBe(false);
    expect(notify).toHaveBeenCalledWith(expect.stringMatching(/could not be opened in its own window/), "warn");
    desktop(null);
    const open = vi.spyOn(window, "open").mockReturnValue(null);
    expect(await openOwnWindow(3, notify)).toBe(true);
    expect(open).toHaveBeenCalledWith("/?photo=3", "_blank", "noopener");
  });

  it("the page at /?photo=<id> is that photo alone; anything else is the whole app", () => {
    expect(ownWindowPath(12)).toBe("/?photo=12");
    expect(ownWindowPhoto("?photo=12")).toBe(12);
    for (const bad of ["", "?photo=", "?photo=0", "?photo=-1", "?photo=1.5", "?photo=abc", "?photo=1e3", "?photo=99999999999999999"]) {
      expect(ownWindowPhoto(bad)).toBeNull();
    }
  });

  it("shows the photo fitted, full size on a click, and plays a video", async () => {
    const { container, unmount } = render(<NoticeProvider><PhotoWindow photoId={2} /></NoticeProvider>);
    const img = await waitFor(() => {
      const el = container.querySelector(".photo-window img");
      expect(el).not.toBeNull();
      return el as HTMLImageElement;
    });
    expect(img.getAttribute("src")).toBe("/img/2/hash2/1/screen");
    expect(container.querySelector(".photo-window")!.getAttribute("data-state")).toBe("fit");
    fireEvent.click(img);
    expect(container.querySelector(".photo-window img")!.getAttribute("src")).toBe("/img/2/hash2/1/full");
    unmount();
    const { container: c2 } = render(<NoticeProvider><PhotoWindow photoId={7} /></NoticeProvider>);
    await waitFor(() => expect(c2.querySelector(".photo-window video")).not.toBeNull());
    expect(c2.querySelector(".photo-window")!.getAttribute("data-state")).toBe("video");
    expect((c2.querySelector("video") as HTMLVideoElement).autoplay).toBe(true);
  });

  it("Esc closes the window; the app's page opens on ?photo= as that window", async () => {
    const close = vi.spyOn(window, "close").mockImplementation(() => undefined);
    window.history.replaceState(null, "", "/?photo=2");
    const { container } = render(<App />);
    await waitFor(() => expect(container.querySelector(".photo-window img")).not.toBeNull());
    expect(container.querySelector(".grid-area")).toBeNull();
    fireEvent.keyDown(window, { key: "Escape" });
    expect(close).toHaveBeenCalled();
  });

  it("a photo that is gone says so in plain words", async () => {
    engine.on("filters/get_photo", () => {
      throw new FakeError(404, "NOT_FOUND", "photo 99 was not found");
    });
    render(<NoticeProvider><PhotoWindow photoId={99} /></NoticeProvider>);
    expect(await screen.findByRole("alert")).toHaveTextContent("This photo is no longer in your library.");
  });

  it("a photo that is gone is not asked for again when the library changes (item 9b)", async () => {
    engine.on("filters/get_photo", () => {
      throw new FakeError(404, "NOT_FOUND", "photo 99 was not found");
    });
    render(<NoticeProvider><PhotoWindow photoId={99} /></NoticeProvider>);
    await screen.findByRole("alert");
    expect(engine.callsTo("filters/get_photo")).toHaveLength(1);
    act(() => {
      signalChange(["photos"]);
      signalChange(["photos"]);
    });
    await new Promise((r) => setTimeout(r, 20));
    expect(engine.callsTo("filters/get_photo")).toHaveLength(1);
    expect(screen.getByRole("alert")).toHaveTextContent("This photo is no longer in your library.");
  });
});
