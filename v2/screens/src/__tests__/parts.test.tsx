import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { App } from "../App";
import { SavedFiltersWindow } from "../components/Dialogs";
import { parseAnswer, takenWords } from "../components/IssuesBox";
import { NoticeArea, NoticeProvider } from "../state/notices";
import { fakeEngine, type FakeEngine } from "../test/fakeEngine";

let engine: FakeEngine;
beforeEach(() => {
  localStorage.clear();
  engine = fakeEngine(6);
});
afterEach(() => engine.restore());

describe("dates in plain words", () => {
  it("reads typed answers as a day, a month or a year", () => {
    expect(parseAnswer("1988")).toEqual({ value: "1988", precision: "year" });
    expect(parseAnswer("1988-7")).toEqual({ value: "1988-07", precision: "month" });
    expect(parseAnswer("1988-07-14")).toEqual({ value: "1988-07-14", precision: "day" });
    expect(parseAnswer("14/07/1988")).toBeNull();
    expect(parseAnswer("1988-13")).toBeNull();
  });

  it("says what is not known", () => {
    expect(takenWords({ value: "2019-06-16T19:48:00", precision: "time", source: "camera" })).toBe("16 June 2019, 19:48");
    expect(takenWords({ value: "1988-07", precision: "month", source: "folder" })).toBe("July 1988, day not known");
    expect(takenWords({ value: "1988", precision: "year", source: "folder" })).toBe("1988, month not known");
    expect(takenWords(null)).toBe("No date");
  });
});

describe("saved filters window", () => {
  it("lists the filters and explains why one in use or a system one cannot be deleted", async () => {
    engine.on("filters/list_saved_filters", () => ({
      items: [
        { filter_id: 1, name: "Needs a date", description: null, is_system: true, used_in_count: 0 },
        { filter_id: 2, name: "Venice", description: null, is_system: false, used_in_count: 2 },
        { filter_id: 3, name: "Old", description: null, is_system: false, used_in_count: 0 },
      ],
      next_cursor: "",
    }));
    engine.on("filters/delete_saved_filter", () => null);
    render(
      <NoticeProvider>
        <SavedFiltersWindow onOpen={() => undefined} onClose={() => undefined} />
        <NoticeArea />
      </NoticeProvider>,
    );
    const venice = (await screen.findByText("Venice")).closest("tr")!;
    fireEvent.click(within(venice).getByRole("button", { name: "Delete" }));
    expect(await screen.findByText(/used by 2 album/)).toBeInTheDocument();
    expect(engine.callsTo("filters/delete_saved_filter")).toHaveLength(0);
    fireEvent.click(within(screen.getByText("Needs a date").closest("tr")!).getByRole("button", { name: "Delete" }));
    expect(await screen.findByText(/System filters cannot be deleted/)).toBeInTheDocument();
    fireEvent.click(within(screen.getByText("Old").closest("tr")!).getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(engine.callsTo("filters/delete_saved_filter")).toEqual([{ filter_id: 3 }]));
  });
});

describe("tabs and sidebar", () => {
  it("opens a new tab, keeps the last one open, and a sidebar node sets the view", async () => {
    engine.on("filters/list_tree_nodes", (p) =>
      p.tree === "library"
        ? { items: [{ node_ref: "library:undated", label: "Undated", count: 2, has_children: false }], next_cursor: "" }
        : { items: [], next_cursor: "" },
    );
    render(<App />);
    await screen.findByRole("gridcell", { name: /IMG_1001/ });
    fireEvent.click(screen.getByRole("button", { name: "Close All photos" }));
    expect(await screen.findByText(/last tab, so it stays open/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "New tab" }));
    await waitFor(() => expect(screen.getAllByRole("tab")).toHaveLength(2));

    fireEvent.click(await screen.findByRole("button", { name: /Undated/ }));
    await waitFor(() => expect(engine.callsTo("filters/get_node_filter")).toContainEqual({ node_ref: "library:undated" }));
    await waitFor(() => expect(screen.getByText("Undated", { selector: ".grid-title" })).toBeInTheDocument());
  });
});
