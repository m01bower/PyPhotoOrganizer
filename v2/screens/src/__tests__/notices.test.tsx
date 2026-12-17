import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { NoticeArea, NoticeProvider, noticeTime, useNotices, type Tone } from "../state/notices";

let api: ReturnType<typeof useNotices>;
function Grab() {
  api = useNotices();
  return null;
}

function show() {
  render(
    <NoticeProvider>
      <Grab />
      <NoticeArea />
    </NoticeProvider>,
  );
}
const say = (text: string, tone?: Tone, action?: { label: string; run: () => void }, key?: string) =>
  act(() => api.notify(text, tone, action, key ? { key } : undefined));
const shown = () => Array.from(document.querySelectorAll(".notice")).map((n) => n.querySelector("span")!.textContent);
const wait = (ms: number) => act(() => void vi.advanceTimersByTime(ms));

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

describe("messages at the bottom", () => {
  it("the same message said again replaces the one showing and starts its time again", () => {
    show();
    for (let i = 0; i < 5; i++) {
      say("Choose a photo first: click one in the grid.");
      wait(1000);
    }
    expect(shown()).toEqual(["Choose a photo first: click one in the grid."]);
    wait(1400);
    expect(shown()).toEqual(["Choose a photo first: click one in the grid."]);
    wait(200);
    expect(shown()).toEqual([]);
  });

  it("D pressed five times: one Undo message that follows the last change", () => {
    show();
    const undo = vi.fn();
    for (let i = 0; i < 5; i++) say(`Red X ${i % 2 ? "off" : "on"}: 1 photo`, "done", { label: "Undo", run: undo });
    expect(shown()).toEqual(["Red X on: 1 photo"]);
    say("Favourite on: 1 photo", "done", { label: "Undo", run: undo });
    expect(shown()).toEqual(["Favourite on: 1 photo"]);
  });

  it("messages with the same key replace one another", () => {
    show();
    say("Marked to delete", "done", undefined, "mark");
    say("Unmarked", "done", undefined, "mark");
    expect(shown()).toEqual(["Unmarked"]);
  });

  it("shows at most two; the oldest goes first", () => {
    show();
    say("one", "warn");
    say("two", "warn");
    say("three", "warn");
    expect(shown()).toEqual(["two", "three"]);
  });

  it("confirmations go after about 2.5 s, warnings and Undo after about 6 s", () => {
    show();
    say("Saved", "done");
    say("Careful", "warn");
    wait(2400);
    expect(shown()).toEqual(["Saved", "Careful"]);
    wait(200);
    expect(shown()).toEqual(["Careful"]);
    wait(3300);
    expect(shown()).toEqual(["Careful"]);
    wait(200);
    expect(shown()).toEqual([]);
    expect(noticeTime({ text: "x", tone: "info" })).toBe(2500);
    expect(noticeTime({ text: "x", tone: "done", action: { label: "Undo", run: () => undefined } })).toBe(6000);
    expect(noticeTime({ text: "x".repeat(400), tone: "info" })).toBe(6000);
  });

  it("an error stays until clicked or Esc", () => {
    show();
    say("Could not save", "error");
    wait(60_000);
    expect(shown()).toEqual(["Could not save"]);
    fireEvent.click(document.querySelector(".notice")!);
    expect(shown()).toEqual([]);
    say("Could not load", "error");
    act(() => void window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" })));
    expect(shown()).toEqual([]);
  });

  it("Undo still runs and closes the message; a message under the pointer waits", () => {
    show();
    const undo = vi.fn();
    say("Red X on: 1 photo", "done", { label: "Undo", run: undo });
    const note = document.querySelector(".notice")!;
    fireEvent.mouseEnter(note);
    wait(20_000);
    expect(shown()).toEqual(["Red X on: 1 photo"]);
    fireEvent.mouseLeave(note);
    wait(5000);
    fireEvent.click(within(screen.getByRole("status")).getByRole("button", { name: "Undo" }));
    expect(undo).toHaveBeenCalledTimes(1);
    expect(shown()).toEqual([]);
  });
});
