import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { App } from "../App";
import { parseAnswer, takenWords } from "../components/IssuesBox";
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


describe("tabs and sidebar", () => {
  it("opens a new tab, keeps the last one open, and a sidebar node sets the view", async () => {
    engine.on("filters/list_tree_nodes", (p) =>
      p.tree === "library"
        ? { items: [{ node_ref: "library:recent", label: "Recent imports", count: 2, has_children: false }], next_cursor: "" }
        : { items: [], next_cursor: "" },
    );
    render(<App />);
    await screen.findByRole("gridcell", { name: /IMG_1001/ });
    fireEvent.click(screen.getByRole("button", { name: "Close All photos" }));
    expect(await screen.findByText(/last tab, so it stays open/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "New tab" }));
    await waitFor(() => expect(screen.getAllByRole("tab")).toHaveLength(2));

    fireEvent.click(await screen.findByRole("button", { name: /^Just imported/ }));
    await waitFor(() => expect(engine.callsTo("filters/get_node_filter")).toContainEqual({ node_ref: "library:recent" }));
    await waitFor(() => expect(screen.getByText("Just imported", { selector: ".grid-title" })).toBeInTheDocument());
  });
});
