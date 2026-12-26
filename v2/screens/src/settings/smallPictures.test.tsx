/** CC-101: the archive folder examples follow every offered choice and own patterns as the engine files them;
 * the photo filter measures the long side; a small picture's Issues box asks to keep it or delete it. */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import type { PhotoFilterSettings, PhotoSummary } from "../api/types";
import { SmallPictureIssue, smallPictureQuestion } from "../components/SmallPictureIssue";
import { NoticeArea, NoticeProvider } from "../state/notices";
import { fakeEngine, type FakeEngine } from "../test/fakeEngine";
import { FOLDER_TEMPLATES, folderExample } from "./GeneralPage";
import { SettingsWindow } from "./SettingsWindow";

let engine: FakeEngine;
beforeEach(() => {
  engine = fakeEngine();
});
afterEach(() => engine.restore());

describe("Archive folders: the example is the folder the photo goes in", () => {
  const day = new Date(2015, 2, 14, 9, 26, 53); // a Saturday
  it("every offered choice", () => {
    expect(FOLDER_TEMPLATES.map(([t]) => folderExample(t, day))).toEqual(["2015 / 03 / 14", "2015 / 03-Mar / 14", "2015 / 03", "2015"]);
  });
  it("own patterns, in any case and with \\ between folders", () => {
    expect(folderExample("{YYYY}/{month_name}", day)).toBe("2015 / March");
    expect(folderExample("{YYYY}/{MM}/{DD} {day_name}", day)).toBe("2015 / 03 / 14 Saturday");
    expect(folderExample("{year}\\{Month_Sname} {day_sname}", day)).toBe("2015 / Mar Sat");
    expect(folderExample("{YYYY}/{month_sname}", new Date(2015, 8, 2))).toBe("2015 / Sep"); // never "Sept"
  });
});

describe("Settings › Import › Photo filter: the long side decides", () => {
  let filter: PhotoFilterSettings;
  beforeEach(() => {
    filter = {
      enabled: true, min_file_size: 20480, min_long_side: 400, ask_long_side: 800, max_width: 50000, max_height: 50000,
      smallest_square: 400, require_exif: false, excluded_name_patterns: ["icon"], camera_overrides_size: true,
    };
    engine.on("imports/get_import_settings", () => ({ file_endings: [], sidecar_extensions: [], skipped_folder_names: [], import_speed: "normal" }));
    engine.on("copies/get_photo_filter_settings", () => filter);
    engine.on("copies/update_photo_filter_settings", (p) => (filter = { ...filter, ...(p.changes as Partial<PhotoFilterSettings>) }));
    engine.on("similar/get_similar_settings", () => ({ on_import: true, time_window_seconds: 120, how_alike: 10 }));
    engine.on("review/get_spot_check_rate", () => 0);
  });

  it("shows plain rows for the two sizes and the 20 KB smallest file, and saves a change", async () => {
    render(
      <NoticeProvider>
        <SettingsWindow page="import" onPage={() => undefined} theme={{ choice: "dark", setChoice: () => undefined }} onClose={() => undefined} />
        <NoticeArea />
      </NoticeProvider>,
    );
    const leave = await screen.findByLabelText("Leave out pictures smaller than");
    await waitFor(() => expect(leave).toHaveValue(400));
    expect(screen.getByLabelText("Ask about pictures smaller than")).toHaveValue(800);
    expect(screen.getByLabelText("Smallest file in KB")).toHaveValue(20);
    expect(screen.queryByLabelText("Smallest width")).toBeNull();
    expect(screen.getAllByText(/long side/).length).toBeGreaterThan(0);
    const ask = screen.getByLabelText("Ask about pictures smaller than");
    fireEvent.change(ask, { target: { value: "700" } });
    fireEvent.blur(ask);
    await waitFor(() => expect(engine.callsTo("copies/update_photo_filter_settings")).toEqual([{ changes: { ask_long_side: 700 } }]));
  });
});

describe("Issues box: a small picture", () => {
  const photo = { photo_id: 5, file_name: "story.jpg", red_x: false } as PhotoSummary;
  const show = (changed: () => void = () => undefined) =>
    render(
      <NoticeProvider>
        <SmallPictureIssue photo={photo} width={640} height={480} onChanged={changed} />
        <NoticeArea />
      </NoticeProvider>,
    );

  it("asks in plain words, with the size", () => {
    expect(smallPictureQuestion(640, 480)).toBe("This picture is only 640 × 480 pixels. It may be a thumbnail, or a copy a messaging app made smaller. Keep it, or delete it?");
    expect(smallPictureQuestion(null, null)).toMatch(/^This picture is small\./);
  });

  it("Keep it clears the question", async () => {
    engine.on("copies/set_small_pictures_kept", () => ({ changed: 1, failed: [] }));
    let changed = 0;
    show(() => changed++);
    fireEvent.click(screen.getByRole("button", { name: "Keep it" }));
    await waitFor(() => expect(engine.callsTo("copies/set_small_pictures_kept")).toEqual([{ photo_ids: [5] }]));
    expect(await screen.findByText(/Kept the picture/)).toBeInTheDocument();
    expect(changed).toBe(1);
  });

  it("Delete it uses the usual delete flow (Red X, then the delete vault)", async () => {
    engine.on("ratings/toggle_red_x", () => ({ changed: 1, failed: [] }));
    engine.on("ratings/delete_red_x_photos", () => ({ changed: 1, failed: [] }));
    show();
    fireEvent.click(screen.getByRole("button", { name: "Delete it" }));
    await waitFor(() => expect(engine.callsTo("ratings/delete_red_x_photos")).toEqual([{ photo_ids: [5] }]));
    expect(engine.callsTo("ratings/toggle_red_x")).toEqual([{ photo_ids: [5] }]);
    expect(await screen.findByText(/Moved the picture to the delete vault/)).toBeInTheDocument();
  });
});
