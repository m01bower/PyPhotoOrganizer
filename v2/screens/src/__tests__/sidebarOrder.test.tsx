/**
 * The sidebar in the operator's order (overrides the boards'): finding photos (Pinned, Library,
 * Folders, Albums, Map, Tags), a thin line, then work (Review, Ratings, Saved filters, Original
 * folders). Review holds Needs review, Duplicates, Similar photos, Location review and Trash, each
 * opening the screen its menu item opens. Features switched off hide their sections and lines.
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { App } from "../App";
import { COMMAND_HOMES } from "../PhotoReview";
import { sidebarSections } from "../components/Sidebar";
import type { Feature } from "../api/types";
import { fakeEngine, photo, type FakeEngine } from "../test/fakeEngine";

let engine: FakeEngine;
let sent: string[];
const listen = (e: Event) => sent.push((e as CustomEvent<string>).detail);
beforeEach(() => {
  localStorage.clear();
  engine = fakeEngine(6);
  sent = [];
  window.addEventListener("pyphoto:menu", listen);
});
afterEach(() => {
  window.removeEventListener("pyphoto:menu", listen);
  engine.restore();
});

const page = <T,>(items: T[]) => ({ items, next_cursor: "", total: items.length });
const sidebar = () => screen.getByRole("navigation", { name: "Sidebar" });
const headings = () => [...sidebar().querySelectorAll(".box-title")].map((e) => e.textContent);
const heading = (name: string) => within(sidebar()).getByRole("button", { name });
/** The first sidebar line whose name starts so (Review › Needs review comes before its level 3 list). */
const line = (name: string) => within(sidebar()).getAllByRole("button", { name: new RegExp(`^${name}`) })[0];

function reviewLists() {
  engine.on("filters/list_tree_nodes", (p) =>
    p.tree === "needs_review"
      ? page([
          { node_ref: "filter:2", label: "Level 2 dates", count: 6, has_children: false },
          { node_ref: "filter:3", label: "Level 3 dates", count: 5, has_children: false },
          { node_ref: "filter:1", label: "Needs a date", count: 4, has_children: false },
          { node_ref: "filter:9", label: "Duplicates", count: 8, has_children: false },
          { node_ref: "filter:10", label: "Similar photos", count: 3, has_children: false },
          { node_ref: "filter:11", label: "Places disagree", count: 2, has_children: false },
        ])
      : page([{ node_ref: "library:all", label: "All photos", count: 6, has_children: false }]),
  );
}

function featuresOff(...off: Feature[]) {
  const all: Feature[] = ["similar_photos", "map_places", "holidays", "ratings_labels", "tags", "underwater_fix"];
  engine.on("settings/get_features", () => all.map((f) => ({ feature: f, on: !off.includes(f), name: f, note: null })));
}

async function start() {
  render(<App />);
  await screen.findByRole("gridcell", { name: /IMG_1001/ });
}

describe("sidebar order", () => {
  it("lists finding photos first, a thin line, then work; Pinned, Library, Albums and Review start open", async () => {
    await start();
    expect(headings()).toEqual(["Pinned", "Library", "Folders", "Albums", "Map", "Tags", "Review", "Ratings", "Saved filters", "Original folders"]);
    expect(sidebarSections()).toEqual(["Pinned", "Library", "Folders", "Albums", "Tags", "Review", "Ratings", "Saved filters", "Original folders"]);
    const divider = within(sidebar()).getByRole("separator");
    expect(divider.previousElementSibling).toHaveTextContent("Tags");
    expect(divider.nextElementSibling).toHaveTextContent("Review");
    for (const open of ["Pinned", "Library", "Albums", "Review"]) expect(heading(open)).toHaveAttribute("aria-expanded", "true");
    for (const closed of ["Folders", "Tags", "Ratings", "Saved filters", "Original folders"]) expect(heading(closed)).toHaveAttribute("aria-expanded", "false");
    expect(within(sidebar()).queryByText("Archive folders")).toBeNull();
    expect(within(sidebar()).queryByText("Trash and duplicates")).toBeNull();
  });

  it("remembers each section's fold, and the Trash line's", async () => {
    await start();
    fireEvent.click(heading("Folders"));
    fireEvent.click(heading("Review"));
    fireEvent.click(heading("Review"));
    fireEvent.click(await within(sidebar()).findByRole("button", { name: "Open Trash" }));
    expect(await within(sidebar()).findByRole("button", { name: /^Marked with Red X/ })).toBeInTheDocument();
    const stored = JSON.parse(localStorage.getItem("pyphoto.folds") ?? "{}");
    expect(stored).toMatchObject({ "side.archive_folders": true, "side.review": true, "side.review.trash": true });
  });
});

describe("the Map line", () => {
  it("opens the map with the M key's command and counts the photos with a place", async () => {
    engine.on("places/get_map_summary", () => ({ years: [], photos_in_view: 42, no_position_count: 0 }));
    await start();
    const map = heading("Map");
    await waitFor(() => expect(map.parentElement?.querySelector(".box-summary")).toHaveTextContent("42"));
    fireEvent.click(map);
    expect(sent).toEqual(["view.map"]);
    expect(COMMAND_HOMES["view.map"]).toBe("the sidebar's Map (M)"); // the sidebar line is the map's home, with the M key
  });

  it("shows no count when the summary cannot be read", async () => {
    await start();
    expect(heading("Map").parentElement?.querySelector(".box-summary")).toBeNull();
  });
});

describe("Review", () => {
  it("holds Needs review with its date levels, Duplicates, Similar photos, Location review and Trash, with counts", async () => {
    reviewLists();
    // the Trash's count: three photos marked with a red X
    engine.on("filters/list_photos", (p) => (p.page_size === 1 ? { ...page([photo(1)]), total: 3 } : page([1, 2, 3, 4, 5, 6].map((i) => photo(i)))));
    await start();
    const labels = () => [...sidebar().querySelectorAll(".node-text")].map((e) => e.textContent);
    await waitFor(() => expect(labels()).toContain("Quick review"));
    const at = (l: string) => labels().indexOf(l);
    expect(at("Needs review")).toBeLessThan(at("Quick review"));
    expect(at("Quick review")).toBeLessThan(at("Needs a date"));
    expect(at("Places disagree")).toBeLessThan(at("Duplicates"));
    expect(at("Duplicates")).toBeLessThan(at("Similar photos"));
    expect(at("Similar photos")).toBeLessThan(at("Location review"));
    expect(at("Location review")).toBeLessThan(at("Trash"));
    expect(labels().filter((l) => l === "Duplicates")).toHaveLength(1); // not repeated under Needs review
    expect(line("Needs review")).toHaveTextContent("11"); // the date levels' photos
    expect(line("Duplicates")).toHaveTextContent("8");
    expect(line("Similar photos")).toHaveTextContent("3");
    expect(line("Trash")).toHaveTextContent("3"); // marked with a red X
    expect(heading("Review").parentElement?.querySelector(".box-summary")).toHaveTextContent("11");
  });

  it("each line opens its screen (the sidebar is the Review screens' home)", async () => {
    reviewLists();
    await start();
    await waitFor(() => expect(line("Location review")).toBeInTheDocument());
    const expected: [string, string, string][] = [
      ["Duplicates", "actions.duplicates", "the sidebar's Review › Duplicates"],
      ["Similar photos", "review.similar", "the sidebar's Review › Similar photos"],
      ["Location review", "review.location", "the sidebar's Review › Location review"],
    ];
    for (const [label, command, item] of expected) {
      sent = [];
      fireEvent.click(line(label));
      expect(sent).toEqual([command]);
      expect(COMMAND_HOMES[command]).toBe(item);
    }
    expect(await screen.findByRole("dialog", { name: "Similar photos" })).toBeInTheDocument();
    fireEvent.click(within(screen.getByRole("dialog", { name: "Similar photos" })).getByRole("button", { name: /Back to photos/ }));

    sent = [];
    fireEvent.click(line("Needs review"));
    expect(sent).toEqual(["actions.needs-review"]);
    expect(await screen.findByRole("dialog", { name: "Needs review" })).toBeInTheDocument();

    fireEvent.click(within(sidebar()).getByRole("button", { name: "Open Trash" }));
    sent = [];
    fireEvent.click(await within(sidebar()).findByRole("button", { name: /^Delete vault/ }));
    expect(sent).toEqual(["file.delete-vault"]);
    expect(COMMAND_HOMES["file.delete-vault"]).toBe("the sidebar's Review › Trash › Delete vault");
  });

  it("Marked with Red X shows the marked photos", async () => {
    await start();
    fireEvent.click(await within(sidebar()).findByRole("button", { name: "Open Trash" }));
    fireEvent.click(await within(sidebar()).findByRole("button", { name: /^Marked with Red X/ }));
    await waitFor(() => expect(engine.callsTo("filters/update_viewer_tab").at(-1)).toMatchObject({ changes: { node_ref: "flag:red_x" } }));
  });
});

describe("features switched off", () => {
  it("hide Map, Tags, Ratings, Similar photos and Location review", async () => {
    reviewLists();
    featuresOff("map_places", "tags", "ratings_labels", "similar_photos");
    await start();
    await waitFor(() => expect(headings()).not.toContain("Map"));
    expect(headings()).toEqual(["Pinned", "Library", "Folders", "Albums", "Review", "Saved filters", "Original folders"]);
    await waitFor(() => expect(line("Duplicates")).toBeInTheDocument());
    expect(within(sidebar()).queryByRole("button", { name: /^Similar photos/ })).toBeNull();
    expect(within(sidebar()).queryByRole("button", { name: /^Location review/ })).toBeNull();
    expect(within(sidebar()).queryByRole("button", { name: /^Places disagree/ })).toBeNull();
    expect(sidebarSections((f) => !["tags", "ratings_labels"].includes(f))).toEqual(["Pinned", "Library", "Folders", "Albums", "Review", "Saved filters", "Original folders"]);
  });

  it("come back when switched on again", async () => {
    featuresOff("tags");
    await start();
    await waitFor(() => expect(headings()).not.toContain("Tags"));
    featuresOff();
    window.dispatchEvent(new Event("pyphoto:features-changed"));
    await waitFor(() => expect(headings()).toContain("Tags"));
  });
});
