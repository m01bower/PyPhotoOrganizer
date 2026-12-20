/** CC-058: the Details panel's words for a photo's iPhone edits, and the Issues box's two answers. */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import type { EditList } from "../api/types";
import { NoticeArea, NoticeProvider } from "../state/notices";
import { fakeEngine, type FakeEngine } from "../test/fakeEngine";
import { iphoneLines } from "./DetailsPanel";
import { IPhoneIssue } from "./IPhoneIssue";

const list = (extra: Partial<EditList>): EditList => ({
  photo_id: 1, edits: [], quarter_turns: 0, can_undo: false, can_redo: false, undo_steps: 0, iphone: null, ...extra,
});

describe("Details: iPhone edits", () => {
  it("names the edits made from the iPhone and the looks only noted", () => {
    const l = list({
      edits: [
        { edit_id: 1, kind: "straighten", name: "Straighten · From iPhone", position: 1, params: {}, from_iphone: true },
        { edit_id: 2, kind: "crop", name: "Crop free · From iPhone", position: 2, params: {}, from_iphone: true },
        { edit_id: 3, kind: "brightness", name: "Brightness +20", position: 3, params: {}, from_iphone: false },
      ],
      iphone: { notes: ["Vivid"], how: "record", question: null },
    });
    expect(iphoneLines(l)).toEqual(["From iPhone: straighten, crop", "Edited on iPhone: Vivid"]);
  });

  it("says nothing for a photo never edited on an iPhone, and a turn alone when that is all", () => {
    expect(iphoneLines(list({}))).toEqual([]);
    expect(iphoneLines(list({ quarter_turns: 1, iphone: { notes: [], how: "record", question: null } }))).toEqual(["From iPhone: turned"]);
  });
});

describe("Issues box: edited on the iPhone and here", () => {
  let engine: FakeEngine;
  beforeEach(() => {
    engine = fakeEngine();
    engine.on("edits/get_edits", () => list({ iphone: { notes: [], how: "record", question: "Use the iPhone's crop, or keep yours?" } }));
    engine.on("edits/set_iphone_edits_choice", () => ({ changed: 1, failed: [] }));
  });
  afterEach(() => engine.restore());

  it("asks the engine's question and sends the answer picked", async () => {
    let changed = 0;
    render(
      <NoticeProvider>
        <IPhoneIssue photoId={1} onChanged={() => changed++} />
        <NoticeArea />
      </NoticeProvider>,
    );
    await screen.findByText("Use the iPhone's crop, or keep yours?");
    fireEvent.click(screen.getByRole("button", { name: "Keep mine" }));
    await waitFor(() => expect(engine.callsTo("edits/set_iphone_edits_choice")).toEqual([{ photo_ids: [1], use: "mine" }]));
    fireEvent.click(await screen.findByRole("button", { name: "Use the iPhone's" }));
    await waitFor(() => expect(engine.callsTo("edits/set_iphone_edits_choice")[1]).toEqual({ photo_ids: [1], use: "iphone" }));
    expect(changed).toBe(2);
  });
});
