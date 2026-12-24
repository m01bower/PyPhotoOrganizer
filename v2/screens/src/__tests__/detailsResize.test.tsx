/** The right panel's divider (item 9d): drags like the sidebar's, stops at its limits, is kept. */
import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { App } from "../App";
import { DETAILS_DEFAULT, DETAILS_MAX, DETAILS_MIN } from "../components/useDetailsWidth";
import { fakeEngine, type FakeEngine } from "../test/fakeEngine";

let engine: FakeEngine;
beforeEach(() => {
  localStorage.clear();
  engine = fakeEngine(3);
});
afterEach(() => engine.restore());

async function start() {
  const r = render(<App />);
  await screen.findByRole("gridcell", { name: /IMG_1001/ });
  return r;
}
const width = () => (document.querySelector(".app") as HTMLElement).style.getPropertyValue("--details-w");
const divider = () => screen.getByRole("separator", { name: "Right panel width" });
function drag(from: number, to: number) {
  fireEvent.mouseDown(divider(), { button: 0, clientX: from });
  fireEvent.mouseMove(window, { clientX: to });
  fireEvent.mouseUp(window, { clientX: to });
}

describe("the right panel divider", () => {
  it("drags wider (to the left) and narrower, stops at its limits and is kept between sessions", async () => {
    const r = await start();
    expect(width()).toBe(`${DETAILS_DEFAULT}px`);
    drag(1000, 900);
    expect(width()).toBe(`${DETAILS_DEFAULT + 100}px`);
    expect(JSON.parse(localStorage.getItem("pyphoto.details") ?? "{}").width).toBe(DETAILS_DEFAULT + 100);
    drag(900, -2000);
    expect(width()).toBe(`${DETAILS_MAX}px`);
    drag(0, 3000);
    expect(width()).toBe(`${DETAILS_MIN}px`);
    fireEvent.keyDown(divider(), { key: "ArrowLeft" });
    expect(width()).toBe(`${DETAILS_MIN + 16}px`);
    r.unmount();
    await start();
    expect(width()).toBe(`${DETAILS_MIN + 16}px`);
    fireEvent.doubleClick(divider());
    expect(width()).toBe(`${DETAILS_DEFAULT}px`);
  });
});
