/**
 * CC-081: the tool bar under the photos (the old Quick edits, moved out of the right panel). On by default;
 * the × hides it with a note and Undo; Ctrl+E, the View choices and Settings › Appearance turn it on and off;
 * the right panel has no Quick edits any more.
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { HIDDEN_WORDS, NOT_HERE_WORDS, SHOWN_WORDS, TOOL_BAR_KEY } from "../components/ToolBar";
import { CHANGEABLE } from "../help/keys";
import { readShowToolBar } from "../settings/appearance";
import { NoticeProvider } from "../state/notices";
import { SettingsWindow } from "../settings/SettingsWindow";
import { fakeEngine, type FakeEngine } from "../test/fakeEngine";

let engine: FakeEngine;
beforeEach(() => {
  localStorage.clear();
  engine = fakeEngine(3);
});
afterEach(() => engine.restore());

async function start() {
  render(<App />);
  await screen.findByRole("gridcell", { name: /IMG_1001/ });
}
const bar = () => document.querySelector(".photo-toolbar");
const cell = (id: number) => screen.getByRole("gridcell", { name: new RegExp(`IMG_${1000 + id}`) });
const ctrlE = () =>
  act(() => {
    document.body.dispatchEvent(new KeyboardEvent("keydown", { key: "e", ctrlKey: true, bubbles: true, cancelable: true }));
  });

describe("the tool bar under the photos", () => {
  it("shows by default with every tool, big and named, and the old Quick edits are gone from the right panel", async () => {
    await start();
    const tools = within(bar() as HTMLElement);
    for (const name of ["Quick Fix", "Red-eye", "Straighten", "Rotate", "Edit", "Underwater fix", "Title", "Tags", "Dates", "Add to album", "Red X"])
      expect(tools.getByRole("button", { name: new RegExp(`${name}$`) })).toBeInTheDocument();
    fireEvent.click(cell(1));
    await waitFor(() => expect(document.querySelector(".details")).not.toBeNull());
    expect(screen.queryByText("Quick edits")).toBeNull();
    expect(document.querySelector(".details .quick-edits, .details .quick")).toBeNull();
    expect(readShowToolBar()).toBe(true);
  });

  it("acts on the chosen photos and explains itself when nothing is chosen (never greyed out)", async () => {
    await start();
    const tools = within(bar() as HTMLElement);
    const rotate = tools.getByRole("button", { name: /Rotate$/ });
    expect(rotate).not.toBeDisabled();
    fireEvent.click(rotate);
    expect(await screen.findByText(/Choose a photo first: click one in the grid, then choose Rotate/)).toBeInTheDocument();
    expect(engine.callsTo("edits/update_orientation")).toHaveLength(0);
    fireEvent.click(cell(1));
    fireEvent.click(cell(2), { shiftKey: true });
    fireEvent.click(rotate);
    await waitFor(() => expect(engine.callsTo("edits/update_orientation")).toHaveLength(1));
    expect(engine.callsTo("edits/update_orientation")[0].photo_ids).toEqual([1, 2]);
    // Edit works on one photo at a time: with two chosen it says so
    fireEvent.click(tools.getByRole("button", { name: /Edit$/ }));
    expect(await screen.findByText(/Edit works on one photo at a time/)).toBeInTheDocument();
    // Red X is the red X of the right-click menu and X
    fireEvent.click(tools.getByRole("button", { name: /Red X$/ }));
    await waitFor(() => expect(engine.callsTo("ratings/toggle_red_x").length).toBeGreaterThan(0));
  });

  it("the × hides it with a note saying how to get it back, and Undo brings it back", async () => {
    await start();
    fireEvent.click(screen.getByRole("button", { name: "Hide the tool bar" }));
    expect(bar()).toBeNull();
    expect(await screen.findByText(HIDDEN_WORDS)).toBeInTheDocument();
    expect(HIDDEN_WORDS).toBe(`Tool bar hidden. Turn it back on in Settings, or press ${TOOL_BAR_KEY}.`);
    expect(localStorage.getItem("pyphoto.toolBar")).toBe("off");
    const undos = screen.getAllByRole("button", { name: "Undo" });
    fireEvent.click(undos[undos.length - 1]);
    await waitFor(() => expect(bar()).not.toBeNull());
  });

  it("Ctrl+E hides and shows it, and leaves the sidebar's Ctrl+B alone", async () => {
    await start();
    ctrlE();
    expect(bar()).toBeNull();
    expect(await screen.findByText(HIDDEN_WORDS)).toBeInTheDocument();
    ctrlE();
    expect(bar()).not.toBeNull();
    expect(await screen.findByText(SHOWN_WORDS)).toBeInTheDocument();
    fireEvent.keyDown(window, { key: "b", ctrlKey: true });
    expect(bar()).not.toBeNull();
    expect(CHANGEABLE.find((k) => k.id === "tool_bar")?.std).toBe(TOOL_BAR_KEY);
    // no other action has the same key
    expect(CHANGEABLE.filter((k) => k.std === TOOL_BAR_KEY)).toHaveLength(1);
  });

  it("Ctrl+E in the large view says where the tool bar is and leaves it as it was (26 Dec 2026)", async () => {
    await start();
    fireEvent.doubleClick(cell(1));
    await screen.findByRole("dialog", { name: "Large photo view" });
    ctrlE();
    expect(await screen.findByText(NOT_HERE_WORDS)).toBeInTheDocument();
    expect(NOT_HERE_WORDS).toBe("The tool bar is on the photo grid. Go back to the photos to use it.");
    expect(readShowToolBar()).toBe(true);
  });

  it("the View choices have Show tools", async () => {
    await start();
    fireEvent.click(screen.getByRole("button", { name: /^View/ }));
    const tools = screen.getByRole("group", { name: "Tool bar" });
    fireEvent.click(within(tools).getByRole("button", { name: "Hidden" }));
    expect(bar()).toBeNull();
    fireEvent.click(within(tools).getByRole("button", { name: "Show tools" }));
    expect(bar()).not.toBeNull();
  });
});

describe("Settings › Appearance", () => {
  it("has Show the tool bar under the photos, on by default, and turning it off is kept", async () => {
    render(
      <NoticeProvider>
        <SettingsWindow page="appearance" onPage={() => undefined} theme={{ choice: "dark", setChoice: () => undefined }} onClose={() => undefined} />
      </NoticeProvider>,
    );
    const sw = await screen.findByRole("switch", { name: /Show the tool bar under the photos/ });
    expect(sw).toHaveAttribute("aria-checked", "true");
    fireEvent.click(sw);
    expect(sw).toHaveAttribute("aria-checked", "false");
    expect(readShowToolBar()).toBe(false);
  });
});

describe("a tool bar narrower than its tools", () => {
  it("keeps one row: the least used tools are in the More menu and work from there", async () => {
    const width = vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockImplementation(function (this: HTMLElement) {
      return this.classList.contains("photo-toolbar-tools") ? 640 : 0;
    });
    const rect = vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (this: HTMLElement) {
      return { x: 0, y: 0, left: 0, top: 0, right: 100, bottom: 30, width: this.dataset.fit ? 100 : 0, height: 30, toJSON: () => ({}) } as DOMRect;
    });
    try {
      await start();
      const row = document.querySelector(".photo-toolbar-tools") as HTMLElement;
      await waitFor(() => expect(within(row).getByRole("button", { name: /More/ })).toBeInTheDocument());
      expect(within(row).queryByRole("button", { name: /Underwater fix$/ })).toBeNull();
      expect(within(row).getByRole("button", { name: /Rotate$/ })).toBeInTheDocument();
      fireEvent.click(cell(1));
      fireEvent.click(within(row).getByRole("button", { name: /More/ }));
      const items = within(screen.getByRole("menu", { name: "More" })).getAllByRole("menuitem");
      expect(items.at(-1)).toHaveTextContent("Underwater fix"); // least used last
      fireEvent.click(within(screen.getByRole("menu", { name: "More" })).getByRole("menuitem", { name: /Quick Fix/ }));
      await waitFor(() => expect(engine.callsTo("edits/add_edit")).toHaveLength(1));
      expect(screen.queryByRole("menu", { name: "More" })).toBeNull();
    } finally {
      width.mockRestore();
      rect.mockRestore();
    }
  });
});

describe("the large view's bottom bar in a narrow window", () => {
  it("keeps Delete and Rotate in sight and puts the buttons used least behind More", async () => {
    const width = vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockImplementation(function (this: HTMLElement) {
      return this.classList.contains("large-tools") ? 640 : 0;
    });
    const rect = vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (this: HTMLElement) {
      return { x: 0, y: 0, left: 0, top: 0, right: 100, bottom: 30, width: this.dataset.fit ? 100 : 0, height: 30, toJSON: () => ({}) } as DOMRect;
    });
    try {
      await start();
      fireEvent.doubleClick(cell(1));
      const view = await waitFor(() => {
        const v = document.querySelector<HTMLElement>(".large-bottom");
        expect(v).not.toBeNull();
        return v!;
      });
      expect(within(view).getByRole("button", { name: /^Delete/ })).toBeInTheDocument();
      expect(within(view).getByRole("button", { name: /^Rotate/ })).toBeInTheDocument();
      expect(within(view).queryByRole("button", { name: /^Print/ })).toBeNull();
      fireEvent.click(within(view).getByRole("button", { name: "More" }));
      expect(within(screen.getByRole("menu", { name: "More" })).getAllByRole("menuitem").at(-1)).toHaveTextContent("Print");
    } finally {
      width.mockRestore();
      rect.mockRestore();
    }
  });
});
