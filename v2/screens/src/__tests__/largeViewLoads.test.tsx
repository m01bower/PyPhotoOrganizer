/**
 * 26 Dec 2026 (owner's screenshot "5 of 10", four empty strip cells, a white stage): the large view opened from
 * Compare side by side or Look-alikes with photos the grid never loaded. It fetches every missing photo, shows
 * "Loading…" meanwhile, and says so when a photo cannot be found: never a blank stage.
 */
import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { LargeView } from "../components/LargeView";
import { resetLoadPhotos } from "../state/loadPhotos";
import { NoticeProvider } from "../state/notices";
import { photoStore } from "../state/photoStore";
import type { Marks } from "../state/useMarks";
import { detail, FakeError, fakeEngine, photo, type FakeEngine } from "../test/fakeEngine";

let engine: FakeEngine;
beforeEach(() => {
  resetLoadPhotos();
  engine = fakeEngine(3);
});
afterEach(() => engine.restore());

const marks: Marks = {
  toggleFavourite: async () => undefined,
  toggleRedX: async () => undefined,
  setRating: async () => undefined,
  setColour: async () => undefined,
};

describe("the large view with photos not in the store", () => {
  it("fetches them, shows Loading… meanwhile, then the photo and every strip cell", async () => {
    const ids = [701, 702, 703, 704, 705];
    engine.on("filters/list_photos", () => ({ items: ids.map((id) => photo(id)), next_cursor: "", total: ids.length }));
    engine.on("filters/get_photo", (p) => detail(photo(p.photo_id as number)));
    render(<NoticeProvider><LargeView ids={ids} startId={703} marks={marks} onClose={() => undefined} onChanged={() => undefined} /></NoticeProvider>);
    expect(screen.getByText("Loading…")).toBeInTheDocument();          // at once, before the engine answers
    const view = screen.getByRole("dialog", { name: "Large photo view" });
    await waitFor(() => expect(view.querySelector(".large-photo img")).not.toBeNull());
    expect(screen.queryByText("Loading…")).toBeNull();
    const asked = engine.callsTo("filters/list_photos")[0] as { filter: { root: { items: { node: { photo_ids: number[] } }[] } } };
    expect(asked.filter.root.items[0].node.photo_ids.sort()).toEqual(ids);
    await waitFor(() => expect(view.querySelectorAll(".large-strip img")).toHaveLength(ids.length));
    expect(photoStore.get(701)?.file_name).toBe("IMG_1701.jpg");
  });

  it("a photo the list leaves out comes one by one, and one the engine cannot find says so", async () => {
    engine.on("filters/list_photos", () => ({ items: [], next_cursor: "", total: 0 }));
    engine.on("filters/get_photo", (p) => {
      if (p.photo_id === 802) throw new FakeError(404, "NOT_FOUND", "no photo");
      return detail(photo(p.photo_id as number));
    });
    const { unmount } = render(
      <NoticeProvider><LargeView ids={[801, 802]} startId={801} marks={marks} onClose={() => undefined} onChanged={() => undefined} /></NoticeProvider>,
    );
    const view = await screen.findByRole("dialog", { name: "Large photo view" });
    await waitFor(() => expect(view.querySelector(".large-photo img")).not.toBeNull());
    unmount();
    render(<NoticeProvider><LargeView ids={[801, 802]} startId={802} marks={marks} onClose={() => undefined} onChanged={() => undefined} /></NoticeProvider>);
    expect(await screen.findByText(/This photo could not be found/)).toBeInTheDocument();
  });
});
