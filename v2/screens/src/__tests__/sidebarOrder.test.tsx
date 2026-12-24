/**
 * The sidebar in the operator's order (overrides the boards'): finding photos (the All photos line,
 * Pinned, Folders, Albums, Map, Tags), a thin line, then work (Review, Ratings,
 * Original folders; saved filters are smart albums now, D-44). Review holds Just imported, Needs review, Duplicates, Similar photos, Location
 * review and Trash, each opening the screen its menu item opens. There is no Library section and no
 * Undated line (Review › Needs review › Needs a date holds those photos). Features switched off hide
 * their sections and lines.
 */
import { signalChange } from "../state/changes";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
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
      : p.tree === "library" && p.parent_ref === "library:recent"
        ? page([{ node_ref: "session:s1", label: "Import of 14 June", count: 2, has_children: false }])
        : page([
            { node_ref: "library:all", label: "All photos", count: 6, has_children: false },
            { node_ref: "library:recent", label: "Recent imports", count: 2, has_children: true },
            { node_ref: "library:undated", label: "Undated", count: 1, has_children: false },
            { node_ref: "library:no_place", label: "No place yet", count: 4, has_children: false },
          ]),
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
  it("lists All photos, finding photos, a thin line, then work; Pinned, Albums and Review start open", async () => {
    await start();
    expect(headings()).toEqual(["All photos", "Pinned", "Folders", "Albums", "Map", "Tags", "Review", "Ratings", "Original folders"]);
    expect(sidebarSections()).toEqual(["Pinned", "Folders", "Albums", "Tags", "Review", "Ratings", "Original folders"]);
    expect(sidebar().firstElementChild).toHaveTextContent(/^All photos/);
    const divider = within(sidebar()).getByRole("separator");
    expect(divider.previousElementSibling).toHaveTextContent("Tags");
    expect(divider.nextElementSibling).toHaveTextContent("Review");
    for (const open of ["Pinned", "Albums", "Review"]) expect(heading(open)).toHaveAttribute("aria-expanded", "true");
    for (const closed of ["Folders", "Tags", "Ratings", "Original folders"]) expect(heading(closed)).toHaveAttribute("aria-expanded", "false");
    expect(within(sidebar()).queryByText("Archive folders")).toBeNull();
    expect(within(sidebar()).queryByText("Trash and duplicates")).toBeNull();
    expect(within(sidebar()).queryByText("Library")).toBeNull();
  });

  it("a remembered fold of the old Library section changes nothing", async () => {
    localStorage.setItem("pyphoto.folds", JSON.stringify({ "side.library": false }));
    await start();
    expect(headings()[0]).toBe("All photos");
    expect(within(sidebar()).queryByText("Library")).toBeNull();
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

describe("the All photos line", () => {
  it("is at the very top with its count, chosen at the start, and chosen again after a narrower line", async () => {
    reviewLists();
    await start();
    const all = heading("All photos");
    await waitFor(() => expect(all.parentElement?.querySelector(".box-summary")).toHaveTextContent("6"));
    const chosen = () => all.closest("section")?.classList.contains("active");
    expect(chosen()).toBe(true); // the first tab shows every photo
    expect(all).toHaveAttribute("aria-current", "true");

    fireEvent.click(await waitFor(() => line("Just imported")));
    await waitFor(() => expect(chosen()).toBe(false));
    expect(line("Just imported").parentElement?.className).toMatch(/active/);

    fireEvent.click(all);
    await waitFor(() => expect(chosen()).toBe(true));
    await waitFor(() => expect(engine.callsTo("filters/get_node_filter").at(-1)).toEqual({ node_ref: "library:all" }));
    expect(line("Just imported").parentElement?.className).not.toMatch(/active/);
  });
});

describe("the Map line", () => {
  it("opens the map on every photo with a place, and counts them", async () => {
    engine.on("places/get_map_summary", () => ({ years: [], photos_in_view: 42, no_position_count: 0 }));
    await start();
    const map = heading("Map");
    await waitFor(() => expect(map.parentElement?.querySelector(".box-summary")).toHaveTextContent("42"));
    fireEvent.click(map);
    expect(sent).toEqual(["view.map.all"]); // the whole library, as its count says, not the list shown now
    expect(COMMAND_HOMES["view.map.all"]).toBe("the sidebar's Map: every photo with a position");
    expect(COMMAND_HOMES["view.map"]).toMatch(/\(M\): the photos shown now/); // M maps the photos shown
  });

  it("shows no count when the summary cannot be read", async () => {
    await start();
    expect(heading("Map").parentElement?.querySelector(".box-summary")).toBeNull();
  });
});

describe("Review", () => {
  it("starts with Just imported, the recent imports below it; there is no Undated line", async () => {
    reviewLists();
    await start();
    const labels = () => [...sidebar().querySelectorAll(".node-text")].map((e) => e.textContent);
    await waitFor(() => expect(labels()).toContain("Just imported"));
    const review = heading("Review").closest("section")!;
    expect(within(review).getAllByRole("treeitem")[0]).toHaveTextContent(/^Just imported2$/);
    expect(labels().indexOf("Just imported")).toBeLessThan(labels().indexOf("Needs review"));
    expect(labels()).not.toContain("Undated");
    expect(labels()).not.toContain("Recent imports");
    expect(labels()).toContain("Needs a date"); // where the undated photos are
    fireEvent.click(within(sidebar()).getByRole("button", { name: "Open Just imported" }));
    expect(await within(review).findByRole("button", { name: /^Import of 14 June/ })).toBeInTheDocument();
    expect(JSON.parse(localStorage.getItem("pyphoto.folds") ?? "{}")).toMatchObject({ "side.review.recent": true });
    fireEvent.click(line("Just imported"));
    await waitFor(() => expect(engine.callsTo("filters/get_node_filter").at(-1)).toEqual({ node_ref: "library:recent" }));
    await waitFor(() => expect(screen.getByText("Just imported", { selector: ".grid-title" })).toBeInTheDocument());
  });

  it("holds Needs review with its date levels, Duplicates, Similar photos, Location review and Trash, with counts", async () => {
    reviewLists();
    // the Trash's count, as the Trash window counts: two photos marked with a red X and one in the delete vault
    engine.on("ratings/list_red_x_photos", () => ({ photos: { ...page([photo(1)]), total: 2 }, count: 2, total_bytes: 2 }));
    engine.on("vault/list_deleted_photos", () => ({ ...page([]), total: 1 }));
    await start();
    const labels = () => [...sidebar().querySelectorAll(".node-text")].map((e) => e.textContent);
    await waitFor(() => expect(labels()).toContain("Quick review"));
    const at = (l: string) => labels().indexOf(l);
    expect(at("Needs review")).toBeLessThan(at("Quick review"));
    expect(at("Quick review")).toBeLessThan(at("Needs a date"));
    expect(at("Places disagree")).toBeLessThan(at("Duplicates"));
    expect(at("Duplicates")).toBeLessThan(at("Similar photos"));
    expect(at("Similar photos")).toBeLessThan(at("Location review"));
    expect(at("Location review")).toBeLessThan(at("No place yet"));
    expect(at("No place yet")).toBeLessThan(at("Trash"));
    expect(line("No place yet")).toHaveTextContent("4"); // CC-096: photos without an approved place
    expect(labels().filter((l) => l === "Duplicates")).toHaveLength(1); // not repeated under Needs review
    expect(line("Needs review")).toHaveTextContent("11"); // the date levels' photos
    expect(line("Duplicates")).toHaveTextContent("8");
    expect(line("Similar photos")).toHaveTextContent("3");
    expect(line("Trash")).toHaveTextContent("3"); // both sections of the Trash window: 2 marked, 1 in the vault
    expect(heading("Review").parentElement?.querySelector(".box-summary")).toHaveTextContent("11");
  });

  it("No place yet lists the photos without a place in the grid (CC-096)", async () => {
    reviewLists();
    await start();
    await waitFor(() => expect(line("No place yet")).toBeInTheDocument());
    fireEvent.click(line("No place yet"));
    await waitFor(() => expect(engine.callsTo("filters/get_node_filter")).toContainEqual({ node_ref: "library:no_place" }));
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
    expect(COMMAND_HOMES["file.delete-vault"]).toBe("the sidebar's Review › Trash › Delete vault (Trash, at In the delete vault)");
  });

  it("Similar photos shows in the main area beside the sidebar, like Needs review, not as a pop-up window", async () => {
    reviewLists();
    engine.on("similar/list_similar_groups", () => page([{ group_id: 4, count: 3, status: "open", first_taken: "2019-06-14T10:00:00", pick_photo_id: 1 }]));
    engine.on("similar/get_similar_group", () => ({
      group_id: 4, count: 3, status: "open", pick_photo_id: 1, first_taken: "2019-06-14T10:00:00",
      members: [1, 2, 3].map((id) => ({ photo: photo(id), closeness_bits: id === 1 ? 0 : 4, decision: null })),
    }));
    await start();
    await waitFor(() => expect(line("Similar photos")).toBeInTheDocument());
    fireEvent.click(line("Similar photos"));
    const pane = await screen.findByRole("dialog", { name: "Similar photos" });
    expect(pane).toHaveClass("rv-pane");                                   // Photo Review's own layout
    expect(document.querySelector(".modal-back, .modal.similar-window")).toBeNull();
    expect(sidebar()).toBeInTheDocument(); // the sidebar stays beside it
    await waitFor(() => expect(line("Similar photos").closest('[role="treeitem"]')).toHaveAttribute("aria-selected", "true"));
    expect(within(pane).getByRole("region", { name: "Stacks" })).toBeInTheDocument();
    expect(await within(pane).findByRole("button", { name: "Compare side by side" })).toBeInTheDocument();  // its actions kept
    expect(within(pane).getByRole("button", { name: "Look-alikes" })).toBeInTheDocument();
    // another sidebar line goes back to the photos
    fireEvent.click(heading("All photos"));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Similar photos" })).toBeNull());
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
    expect(headings()).toEqual(["All photos", "Pinned", "Folders", "Albums", "Review", "Original folders"]);
    await waitFor(() => expect(line("Duplicates")).toBeInTheDocument());
    expect(within(sidebar()).queryByRole("button", { name: /^Similar photos/ })).toBeNull();
    expect(within(sidebar()).queryByRole("button", { name: /^Location review/ })).toBeNull();
    expect(within(sidebar()).queryByRole("button", { name: /^No place yet/ })).toBeNull();
    expect(within(sidebar()).queryByRole("button", { name: /^Places disagree/ })).toBeNull();
    expect(sidebarSections((f) => !["tags", "ratings_labels"].includes(f))).toEqual(["Pinned", "Folders", "Albums", "Review", "Original folders"]);
  });

  it("come back when switched on again", async () => {
    featuresOff("tags");
    await start();
    await waitFor(() => expect(headings()).not.toContain("Tags"));
    featuresOff();
    act(() => signalChange(["settings"]));
    await waitFor(() => expect(headings()).toContain("Tags"));
  });
});
