import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { LargeView } from "../components/LargeView";
import { PhotoCell, RED_X_STROKE, redXStrokePx } from "../components/PhotoCell";
import { NoticeProvider } from "../state/notices";
import { photoStore } from "../state/photoStore";
import type { Marks } from "../state/useMarks";
import { fakeEngine, photo, type FakeEngine } from "../test/fakeEngine";

let engine: FakeEngine;
beforeEach(() => {
  engine = fakeEngine(3);
});
afterEach(() => engine.restore());

const marks: Marks = {
  toggleFavourite: async () => undefined,
  toggleRedX: async () => undefined,
  setRating: async () => undefined,
  setColour: async () => undefined,
  undo: async () => undefined,
};

function line(svg: Element) {
  return svg.querySelector("line")!;
}

describe("the red X", () => {
  it("the large view shows the same mark as the grid, scaled to the photo", async () => {
    const p = photo(2, { red_x: true });
    photoStore.put([p]);
    const { container } = render(<PhotoCell photo={p} photoId={2} size="medium" selected={false} focused={false} />);
    const grid = container.querySelector(".red-x")!;
    render(<NoticeProvider><LargeView ids={[2]} startId={2} marks={marks} onClose={() => undefined} onChanged={() => undefined} /></NoticeProvider>);
    const view = await screen.findByRole("dialog", { name: "Large photo view" });
    const big = await waitFor(() => {
      const el = view.querySelector(".large-photo .red-x");
      expect(el).not.toBeNull();
      return el!;
    });
    // One mark: the same drawing in both places.
    expect(big.outerHTML).toBe(grid.outerHTML);
    // Its stroke is in the drawing's units, fitted to the shorter side: it grows with the photo.
    expect(big.getAttribute("viewBox")).toBe("0 0 100 100");
    expect(big.getAttribute("preserveAspectRatio")).toBe("xMidYMid meet");
    expect(line(big).getAttribute("stroke-width")).toBe(String(RED_X_STROKE));
    expect(line(big).getAttribute("vector-effect")).toBeNull();
    expect(redXStrokePx(160, 120)).toBeCloseTo(6.6);
    expect(redXStrokePx(1600, 900)).toBeCloseTo(49.5);
  });

  it("a photo without the mark has no X", async () => {
    photoStore.put([photo(1, { red_x: false })]);
    render(<NoticeProvider><LargeView ids={[1]} startId={1} marks={marks} onClose={() => undefined} onChanged={() => undefined} /></NoticeProvider>);
    const view = await screen.findByRole("dialog", { name: "Large photo view" });
    expect(view.querySelector(".large-photo .red-x")).toBeNull();
  });
});
