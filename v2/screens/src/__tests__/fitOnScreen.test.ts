import { describe, expect, it } from "vitest";
import { fitAt } from "../components/useFitOnScreen";

// A 240×400 menu in a 1200×800 window.
const W = 240, H = 400, VW = 1200, VH = 800;

describe("a right-click menu stays inside the window", () => {
  it("opens down and right from the pointer when it fits", () => {
    expect(fitAt(100, 100, W, H, VW, VH)).toEqual({ left: 100, top: 100 });
  });

  it("opens upwards from a photo low in the grid", () => {
    expect(fitAt(100, 700, W, H, VW, VH)).toEqual({ left: 100, top: 300 });
  });

  it("opens to the left near the right edge", () => {
    expect(fitAt(1100, 100, W, H, VW, VH)).toEqual({ left: 860, top: 100 });
  });

  it("sits against the top edge when neither way has room for the whole menu", () => {
    expect(fitAt(100, 350, W, H, VW, 600)).toEqual({ left: 100, top: 192 });
    expect(fitAt(100, 300, W, 900, VW, VH)).toEqual({ left: 100, top: 8 });
  });
});
