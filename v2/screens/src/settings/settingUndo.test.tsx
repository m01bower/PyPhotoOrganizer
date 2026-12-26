/**
 * CC-102 (owner 26 Dec 2026): "Shots taken within" was changed and Ctrl+Z took back the change before it. A settings
 * change is now a step in the app's undo history, named "Shots taken within 10 minutes → 2 minutes", and Ctrl+Z asks
 * first, saying what it will take back.
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import type { SimilarSettings } from "../api/types";
import { NoticeArea, NoticeProvider, UndoButton, UNDO_QUESTION } from "../state/notices";
import { fakeEngine, type FakeEngine } from "../test/fakeEngine";
import { ImportPage } from "./ImportPage";
import { changedParts } from "./parts";
import { secondsWords } from "./settingUndo";

let engine: FakeEngine;
let similar: SimilarSettings;
let spot: number;

beforeEach(() => {
  engine = fakeEngine(3);
  similar = { on_import: true, time_window_seconds: 120, threshold_bits: 10 };
  spot = 20;
  engine.on("imports/get_import_settings", () => ({ file_endings: [".jpg"], sidecar_extensions: [".xmp"], import_speed: "normal", skipped_folder_names: [] }));
  engine.on("copies/get_photo_filter_settings", () => ({
    enabled: true, min_file_size: 51200, min_width: 800, min_height: 600, max_width: 0, max_height: 0, smallest_square: 400,
    require_exif: false, excluded_name_patterns: ["icon"], camera_overrides_size: true,
  }));
  engine.on("similar/get_similar_settings", () => similar);
  engine.on("similar/update_similar_settings", (p) => (similar = { ...similar, ...(p.changes as Partial<SimilarSettings>) }));
  engine.on("review/get_spot_check_rate", () => spot);
  engine.on("review/set_spot_check_rate", (p) => (spot = p.rate as number));
});
afterEach(() => engine.restore());

function shown() {
  render(
    <NoticeProvider>
      <UndoButton />
      <ImportPage />
      <NoticeArea />
    </NoticeProvider>,
  );
}
const ctrlZ = () =>
  act(() => {
    document.body.dispatchEvent(new KeyboardEvent("keydown", { key: "z", ctrlKey: true, bubbles: true, cancelable: true }));
  });

describe("settings changes in the undo history", () => {
  it("Shots taken within: the change is named, Ctrl+Z asks first saying what it takes back, then puts it back", async () => {
    shown();
    const group = await screen.findByRole("radiogroup", { name: "Shots taken within" });
    await waitFor(() => expect(within(group).getByLabelText("2 minutes (standard)")).toBeChecked());
    fireEvent.click(within(group).getByLabelText("10 minutes"));
    expect(await screen.findByText("Shots taken within: now 10 minutes (was 2 minutes).")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Undo" })).toHaveAttribute("title", "Undo: Shots taken within 10 minutes → 2 minutes (Ctrl+Z)");

    ctrlZ();
    const ask = await screen.findByRole("alertdialog", { name: UNDO_QUESTION });
    expect(ask).toHaveTextContent("Shots taken within 10 minutes → 2 minutes");
    expect(engine.callsTo("similar/update_similar_settings")).toHaveLength(1);        // nothing undone yet
    fireEvent.click(within(ask).getByRole("button", { name: "Undo" }));
    await waitFor(() => expect(engine.callsTo("similar/update_similar_settings")[1]).toEqual({ changes: { time_window_seconds: 120 } }));
    expect(await screen.findByText("Shots taken within is back to 2 minutes.")).toBeInTheDocument();
    await waitFor(() => expect(within(group).getByLabelText("2 minutes (standard)")).toBeChecked());
  });

  it("Keep it leaves the setting as it is; a plain number setting is undone too", async () => {
    shown();
    const box = await screen.findByLabelText("Spot check one in");
    await waitFor(() => expect(box).toHaveValue(20));
    fireEvent.change(box, { target: { value: "50" } });
    fireEvent.blur(box);
    expect(await screen.findByText("Spot check: now one in 50 (was one in 20).")).toBeInTheDocument();
    ctrlZ();
    fireEvent.click(within(await screen.findByRole("alertdialog", { name: UNDO_QUESTION })).getByRole("button", { name: "Keep it" }));
    expect(engine.callsTo("review/set_spot_check_rate")).toEqual([{ rate: 50 }]);
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));                      // the top bar's Undo names it and does not ask
    await waitFor(() => expect(engine.callsTo("review/set_spot_check_rate")).toEqual([{ rate: 50 }, { rate: 20 }]));
  });

  it("words and parts", () => {
    expect(secondsWords(2)).toBe("2 seconds");
    expect(secondsWords(60)).toBe("1 minute");
    expect(secondsWords(600)).toBe("10 minutes");
    expect(changedParts({ a: 1, b: [1] }, { a: 1, b: [2] })).toEqual(["b"]);
    expect(changedParts(3, 4)).toEqual([""]);
    expect(changedParts(3, 3)).toEqual([]);
  });
});
