import { act, fireEvent, render, screen } from "@testing-library/react";
import { useEffect } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { NOTHING_TO_UNDO, NoticeArea, NoticeProvider, STATUS_MS, StatusSlot, UndoButton, noticeTime, useNotices, type Tone } from "../state/notices";

let api: ReturnType<typeof useNotices>;
function Grab() {
  api = useNotices();
  return null;
}

/** With `bar`, the top bar's Undo button and the status line's place, as in the app. */
function show(extra?: React.ReactNode, bar = true) {
  render(
    <NoticeProvider>
      <Grab />
      {bar && (
        <header className="topbar">
          <StatusSlot />
          <UndoButton />
        </header>
      )}
      {extra}
      <NoticeArea />
    </NoticeProvider>,
  );
}
const say = (text: string, tone?: Tone, action?: { label: string; run: () => unknown }, key?: string) =>
  act(() => api.notify(text, tone, action as { label: string; run: () => void }, key ? { key } : undefined));
const shown = () => Array.from(document.querySelectorAll(".notice")).map((n) => n.querySelector("span")!.textContent);
const wait = (ms: number) => act(() => void vi.advanceTimersByTime(ms));
const flush = () => act(async () => void (await Promise.resolve()));
const undoButton = () => screen.getByRole("button", { name: "Undo" });
const ctrlZ = (target: Element | Window = window) => act(() => void fireEvent.keyDown(target, { key: "z", ctrlKey: true }));

beforeEach(() => vi.useFakeTimers());
afterEach(() => vi.useRealTimers());

describe("the status line", () => {
  it("shows one line in the top bar: the newest replaces the one before, never stacking", () => {
    show();
    say("Saved");
    say("Favourite on: 1 photo", "done");
    say("Red X on: 1 photo", "done", { label: "Undo", run: () => undefined });
    expect(shown()).toEqual(["Red X on: 1 photo"]);
    expect(document.querySelector(".status-slot .status-line")).not.toBeNull();
    expect(document.querySelector(".notices .status-line")).toBeNull();
    // no Undo button in the message: Undo is in the top bar
    expect(screen.getAllByRole("button", { name: "Undo" })).toHaveLength(1);
  });

  it("a message about the same thing replaces the one before it, also a warning at the bottom", () => {
    show();
    say("Wait for my approval is off.", "warn", undefined, "feature.review");
    say("Wait for my approval is on.", "done", undefined, "feature.review");
    expect(shown()).toEqual(["Wait for my approval is on."]);
    say("Something else needs care.", "warn");
    expect(shown()).toHaveLength(2);
  });

  it("fades after about 4 s; under the pointer it waits", () => {
    show();
    say("Saved", "done");
    wait(STATUS_MS - 100);
    expect(shown()).toEqual(["Saved"]);
    wait(200);
    expect(shown()).toEqual([]);
    say("Saved again", "done");
    fireEvent.mouseEnter(document.querySelector(".status-line")!);
    wait(20_000);
    expect(shown()).toEqual(["Saved again"]);
    fireEvent.mouseLeave(document.querySelector(".status-line")!);
    wait(STATUS_MS + 100);
    expect(shown()).toEqual([]);
    expect(noticeTime({ tone: "info" })).toBe(4000);
    expect(noticeTime({ tone: "warn" })).toBe(6000);
    expect(noticeTime({ tone: "error" })).toBeNull();
  });

  it("keeps a button such as Show folder in the line while it shows", () => {
    show();
    const open = vi.fn();
    say("Exported 3 photos to For Mum.", "done", { label: "Show folder", run: open });
    fireEvent.click(screen.getByRole("button", { name: "Show folder" }));
    expect(open).toHaveBeenCalledTimes(1);
    expect(shown()).toEqual([]);
  });

  it("without a top bar (a window covers it) the line shows at the bottom", () => {
    show(undefined, false);
    say("Saved", "done");
    expect(document.querySelector(".notices .status-line")).not.toBeNull();
  });
});

describe("warnings and errors", () => {
  it("an error stays until closed with the big ×, a click or Esc; only one shows", () => {
    show();
    say("Could not save", "error");
    say("Could not load", "error");
    wait(60_000);
    expect(shown()).toEqual(["Could not load"]);
    const close = screen.getByRole("button", { name: "Close message" });
    expect(close.className).toContain("close-btn");
    fireEvent.click(close);
    expect(shown()).toEqual([]);
    say("Could not load", "error");
    act(() => void window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" })));
    expect(shown()).toEqual([]);
  });

  it("a warning and the status line show together, each one line; the warning goes after about 6 s", () => {
    show();
    say("Saved", "done");
    say("Careful", "warn");
    say("Very careful", "warn");
    expect(shown()).toEqual(["Saved", "Very careful"]);
    wait(5900);
    expect(shown()).toEqual(["Very careful"]);
    wait(200);
    expect(shown()).toEqual([]);
  });
});

describe("Undo in the top bar", () => {
  it("its tooltip names what it will undo; a click takes back the newest change and says so", async () => {
    show();
    const ran: string[] = [];
    say("Red X on: 1 photo", "done", { label: "Undo", run: () => ran.push("red x") });
    say("Date set to 2019 for 3 photos", "done", { label: "Undo", run: () => ran.push("date") });
    expect(undoButton()).toHaveAttribute("title", "Undo: Date set to 2019 for 3 photos (Ctrl+Z)");
    fireEvent.click(undoButton());
    await flush();
    expect(ran).toEqual(["date"]);
    expect(shown()).toEqual(["Undone: Date set to 2019 for 3 photos"]);
    expect(undoButton()).toHaveAttribute("title", "Undo: Red X on: 1 photo (Ctrl+Z)");
  });

  it("with nothing to undo it is not greyed out: a click explains", async () => {
    show();
    expect(undoButton()).not.toBeDisabled();
    expect(undoButton().title).toMatch(/nothing to undo/i);
    fireEvent.click(undoButton());
    await flush();
    expect(shown()).toEqual([NOTHING_TO_UNDO]);
  });

  it("a change whose undo fails is explained plainly and dropped", async () => {
    show();
    say("Moved Rome into Italy.", "done", { label: "Undo", run: () => Promise.reject(new Error("The album is gone.")) });
    fireEvent.click(undoButton());
    await flush();
    await flush();
    expect(shown()).toContain('Could not undo "Moved Rome into Italy": The album is gone.');
    expect(undoButton().title).toMatch(/nothing to undo/i);
  });
});

describe("Ctrl+Z", () => {
  it("takes back the newest change anywhere no window or field keeps the key", async () => {
    show(<input aria-label="Name" />);
    const run = vi.fn();
    say("Favourite on: 1 photo", "done", { label: "Undo", run });
    ctrlZ(screen.getByRole("textbox", { name: "Name" })); // a text field keeps its own typing undo
    expect(run).not.toHaveBeenCalled();
    ctrlZ();
    await flush();
    expect(run).toHaveBeenCalledTimes(1);
  });

  it("a window with an undo of its own (compare, Waiting, the editor) keeps the key: one press undoes once", async () => {
    const own = vi.fn();
    function Compare() {
      useEffect(() => {
        const key = (e: KeyboardEvent) => e.ctrlKey && e.key === "z" && own();
        window.addEventListener("keydown", key);
        return () => window.removeEventListener("keydown", key);
      }, []);
      return <div className="compare-view" />;
    }
    show(<Compare />);
    const run = vi.fn();
    say("Kept 1, 3 to the delete vault", "done", { label: "Undo", run });
    ctrlZ();
    await flush();
    expect(own).toHaveBeenCalledTimes(1);
    expect(run).not.toHaveBeenCalled();
  });

  it("leaves the key to Help and the keys window", async () => {
    show(<div className="hp-window" />);
    const run = vi.fn();
    say("Stars cleared: 1 photo", "done", { label: "Undo", run });
    ctrlZ();
    await flush();
    expect(run).not.toHaveBeenCalled();
  });

  it("in Settings takes back a change made there (CC-102)", async () => {
    show(<div className="st-window" />);
    const run = vi.fn();
    say("Spot check: now one in 50 (was one in 20).", "done", { label: "Undo", run });
    ctrlZ();
    await flush();
    expect(run).toHaveBeenCalledTimes(1);
  });

  it("reaches past a window that keeps every other key from the grid (Needs review, Duplicates)", async () => {
    function Review() {
      useEffect(() => {
        const key = (e: KeyboardEvent) => e.stopPropagation();
        window.addEventListener("keydown", key, true);
        return () => window.removeEventListener("keydown", key, true);
      }, []);
      return <div className="rv-pane" />;
    }
    show(<Review />);
    const run = vi.fn();
    say("Date set to 2019 for 3 photos", "done", { label: "Undo", run });
    ctrlZ();
    await flush();
    expect(run).toHaveBeenCalledTimes(1);
  });
});

describe("what Undo says", () => {
  it("only why it could not, when the engine has nothing to take back (not Undone as well)", async () => {
    show();
    say("Title set on the photo.", "done", { label: "Undo", run: () => Promise.reject(new Error("there is nothing to undo")) });
    fireEvent.click(undoButton());
    await flush();
    await flush();
    expect(shown().filter((t) => /undo|undone/i.test(t ?? ""))).toEqual(['Could not undo "Title set on the photo": there is nothing to undo']);
  });

  it("the change alone, not what its message said about afterwards", async () => {
    show();
    say("Deleted the album Holiday. Its photos are still in Photos.", "done", { label: "Undo", run: () => undefined });
    fireEvent.click(undoButton());
    await flush();
    expect(shown()).toEqual(["Undone: Deleted the album Holiday"]);
  });

  it("its own words when the change has some", async () => {
    show();
    say("Tool bar hidden. Turn it back on in Settings.", "info", { label: "Undo", run: () => "The tool bar is back under the photos." });
    fireEvent.click(undoButton());
    await flush();
    expect(shown()).toEqual(["The tool bar is back under the photos."]);
  });
});
