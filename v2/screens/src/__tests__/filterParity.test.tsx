/**
 * The filter bar and filter window as their boards (FilterFinal, FilterFinalMarks, FilterFinalAdd,
 * FilterFinalWindow): a date range with both ends, common choices on each line, the Marks
 * drop-down, the checklist of what is on the bar, numbered groups and the Reads as sentence.
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { filterSentence, makeFilter } from "../api/filters";
import type { Filter, FilterRule } from "../api/types";
import { FilterBar } from "../components/FilterBar";
import { FilterBuilder } from "../components/FilterBuilder";
import { RuleEditor } from "../components/RuleEditor";
import { NoticeArea, NoticeProvider } from "../state/notices";
import { fakeEngine, type FakeEngine } from "../test/fakeEngine";

const page = <T,>(items: T[]) => ({ items, next_cursor: "", total: items.length });
let engine: FakeEngine;
let shortcuts: string[];

function shown(ui: JSX.Element) {
  return render(
    <NoticeProvider>
      {ui}
      <NoticeArea />
    </NoticeProvider>,
  );
}

beforeEach(() => {
  engine = fakeEngine(3);
  shortcuts = ["rule:date_window", "section:marks", "rule:favourite", "rule:original_folder", "rule:issue"];
  engine.on("filters/get_filter_bar_shortcuts", () => ({ shortcuts, is_default: true }));
  engine.on("filters/set_filter_bar_shortcuts", (p) => {
    shortcuts = (p.shortcuts as string[] | null) ?? ["rule:date_window"];
    return { shortcuts, is_default: p.shortcuts === null };
  });
  engine.on("filters/list_saved_filters", () => page([{ filter_id: 3, name: "Best of", is_system: false, used_in_count: 0, description: null }]));
  engine.on("filters/list_photo_groups", (p) => {
    const level = (p.group_by as string[])[0];
    const groups =
      level === "original_folder"
        ? [
            { keys: ["Phone/DCIM"], label: "Phone/DCIM", level: 1, count: 3 },
            { keys: ["D:/Cards/2019 Tuscany"], label: "D:/Cards/2019 Tuscany", level: 1, count: 18 },
            { keys: ["none"], label: "No original folder", level: 1, count: 2 },
          ]
        : [];
    return { groups: page(groups), photo_count: 23 };
  });
  engine.on("ratings/list_tags", () => page([{ tag_path: "Family", name: "Family", count: 10, has_children: false }]));
  engine.on("filters/list_holidays", () => page([]));
  engine.on("filters/list_tree_nodes", () => page([]));
  engine.on("albums/list_albums", () => page([]));
  engine.on("imports/list_import_sources", () =>
    page([
      { root_id: 21, name: "Picasa", kind: "folder", is_reachable: true, last_imported: null, new_photo_count: null },
      { root_id: 22, name: "Laptop", kind: "folder", is_reachable: true, last_imported: null, new_photo_count: null },
    ]),
  );
});
afterEach(() => engine.restore());

describe("Date › Between", () => {
  it("keeps the End field once the start is filled, so a range can be entered", () => {
    let rule: FilterRule | null = null;
    const onChange = vi.fn((r: FilterRule | null) => (rule = r));
    const { rerender } = render(<RuleEditor kind="date_window" rule={undefined} onChange={onChange} />);
    fireEvent.change(screen.getByLabelText("Start"), { target: { value: "2019-06-14" } });
    rerender(<RuleEditor kind="date_window" rule={rule ?? undefined} onChange={onChange} />);
    expect(screen.getByRole("button", { name: "Between" })).toHaveAttribute("aria-pressed", "true");
    fireEvent.change(screen.getByLabelText("End"), { target: { value: "2019-06-21" } });
    expect(rule).toMatchObject({ kind: "date_window", ranges: [{ start: "2019-06-14", end: "2019-06-21" }] });
  });

  it("After shows one field and still reads after", () => {
    const onChange = vi.fn();
    render(<RuleEditor kind="date_window" rule={{ type: "rule", kind: "date_window", ranges: [{ start: "2019-06-14", end: null }] }} onChange={onChange} />);
    expect(screen.getByRole("button", { name: "After" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.queryByLabelText("End")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Between" }));
    expect(screen.getByLabelText("End")).toBeInTheDocument();
  });
});

describe("the filter bar", () => {
  it("Marks opens one drop-down with a line per mark, common choices on each, and Done", async () => {
    const onChange = vi.fn();
    shown(<FilterBar filter={null} onChange={onChange} onOpenWindow={() => {}} onSaved={() => {}} effective={null} />);
    fireEvent.click(await screen.findByRole("button", { name: "Marks" }));
    const pop = await screen.findByRole("dialog", { name: "Marks" });
    for (const name of ["Rating", "Colour label", "Favourite", "Red X"]) expect(within(pop).getByRole("button", { name })).toBeInTheDocument();
    fireEvent.click(within(pop).getByRole("button", { name: "Rating: 4 or more" }));
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ root: expect.objectContaining({ items: [expect.objectContaining({ node: { type: "rule", kind: "rating", number_ranges: [{ min: 4, max: null }] } })] }) }));
    fireEvent.click(within(pop).getByRole("button", { name: "Done" }));
    expect(screen.queryByRole("dialog", { name: "Marks" })).toBeNull();
  });

  it("Original folder lists the library's folders, most photos first, as one-click choices", async () => {
    const onChange = vi.fn();
    shown(<FilterBar filter={null} onChange={onChange} onOpenWindow={() => {}} onSaved={() => {}} effective={null} />);
    fireEvent.click(await screen.findByRole("button", { name: "Original folder" }));
    const pop = await screen.findByRole("dialog", { name: "Original folder" });
    const picks = await within(pop).findAllByRole("button", { name: /^Original folder: / });
    expect(picks.map((b) => b.textContent)).toEqual(["2019 Tuscany", "DCIM"]);
    fireEvent.click(picks[0]);
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ root: expect.objectContaining({ items: [expect.objectContaining({ node: expect.objectContaining({ kind: "original_folder", folder: "D:/Cards/2019 Tuscany" }) })] }) }));
  });

  it("shows chips with a plain and between them; a click on it reads or", () => {
    const f: Filter = makeFilter([
      { type: "rule", kind: "date_window", ranges: [{ start: "2019-06-14", end: "2019-06-21" }] },
      { type: "rule", kind: "favourite", negate: true },
    ]);
    const onChange = vi.fn();
    shown(<FilterBar filter={f} onChange={onChange} onOpenWindow={() => {}} onSaved={() => {}} effective={f} />);
    const row = screen.getByLabelText("Filters in use");
    expect(row).toHaveTextContent("Date 14 to 21 June 2019");
    expect(row).toHaveTextContent("Favourite no");
    fireEvent.click(within(row).getByRole("button", { name: "and" }));
    expect(onChange.mock.calls[0][0].root.items[1].join).toBe("or");
  });

  it("the checklist shows each section as a box, saved filters too, and Back to the default five once changed", async () => {
    shown(<FilterBar filter={null} onChange={vi.fn()} onOpenWindow={() => {}} onSaved={() => {}} effective={null} />);
    fireEvent.click(await screen.findByRole("button", { name: "Choose what is on the bar" }));
    const list = await screen.findByRole("dialog", { name: "Choose what is on the bar" });
    expect(within(list).getByText("Show on the bar")).toBeInTheDocument();
    expect(within(list).getByText("Saved filters")).toBeInTheDocument();
    expect(within(list).queryByRole("button", { name: "Back to the default five" })).toBeNull();
    fireEvent.click(within(list).getByRole("checkbox", { name: "Holiday" }));
    await waitFor(() => expect(engine.callsTo("filters/set_filter_bar_shortcuts")).toHaveLength(1));
    fireEvent.click(await within(list).findByRole("button", { name: "Back to the default five" }));
    await waitFor(() => expect(engine.callsTo("filters/set_filter_bar_shortcuts").at(-1)).toEqual({ shortcuts: null }));
  });
});

describe("the filter window's builder", () => {
  it("numbers groups, lights a rule set in another group and adds new rules to the target group", async () => {
    let value: Filter = makeFilter([{ type: "rule", kind: "favourite" }]);
    const onChange = vi.fn((f: Filter) => (value = f));
    const { rerender } = shown(<FilterBuilder value={value} onChange={onChange} />);
    fireEvent.click(screen.getByRole("button", { name: "Add a group" }));
    rerender(
      <NoticeProvider>
        <FilterBuilder value={value} onChange={onChange} />
      </NoticeProvider>,
    );
    const right = screen.getByLabelText("Your filter");
    expect(right).toHaveTextContent("Group 1");
    expect(right).toHaveTextContent("Group 2");
    expect(within(right).getByText("New rules go here")).toBeInTheDocument();
    // Favourite sits in Group 1; Group 2 takes new rules, yet the line still shows it.
    expect(screen.getByRole("button", { name: "Favourite: Yes" })).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(screen.getByRole("button", { name: "Rating: 5 stars" }));
    const g2 = value.root.items[1].node;
    expect(g2.type === "group" && g2.items[0].node).toMatchObject({ kind: "rating" });
  });

  it("a section heading folds its lines", () => {
    shown(<FilterBuilder value={makeFilter()} onChange={vi.fn()} />);
    expect(screen.getByRole("button", { name: "Rating" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Marks" }));
    expect(screen.queryByRole("button", { name: "Rating" })).toBeNull();
  });
});

describe("the Library and Date quality lines (CC-011)", () => {
  it("Library lists the sources by name and makes a library rule; its chip names it", async () => {
    let value: Filter = makeFilter();
    const onChange = vi.fn((f: Filter) => (value = f));
    shown(<FilterBuilder value={value} onChange={onChange} />);
    fireEvent.click(await screen.findByRole("button", { name: "Library: Picasa" }));
    expect(value.root.items[0].node).toEqual({ type: "rule", kind: "library", root_ids: [21] });
    expect(filterSentence(value)).toBe("Library is Picasa");
  });

  it("every board line of Date quality is there, with its common choices", () => {
    let value: Filter = makeFilter();
    const view = () => (
      <NoticeProvider>
        <FilterBuilder value={value} onChange={(f) => (value = f)} />
      </NoticeProvider>
    );
    const { rerender } = render(view());
    for (const name of ["Date level", "Date Score", "Review status", "Issues", "Date conflict", "Date flags", "Folder reliability", "Photos in folder", "Accepted by", "Status keywords"]) {
      expect(screen.getByRole("button", { name })).toBeInTheDocument();
    }
    fireEvent.click(screen.getByRole("button", { name: "Folder reliability: 90% or more" }));
    expect(value.root.items[0].node).toEqual({ type: "rule", kind: "folder_reliability", number_ranges: [{ min: 90, max: null }] });
    rerender(view());
    fireEvent.click(screen.getByRole("button", { name: "Status keywords: Wrong Dates" }));
    expect(filterSentence(value)).toBe("Folder reliability is 90% or more, and Status keywords is Wrong Dates");
  });
});

describe("Add another date rule", () => {
  it("starts a second date rule in the same group, joined with and, once it has a date", () => {
    let value: Filter = makeFilter([{ type: "rule", kind: "date_window", ranges: [{ start: "2019-01-01", end: "2019-12-31" }] }]);
    const onChange = vi.fn((f: Filter) => (value = f));
    const view = () => (
      <NoticeProvider>
        <FilterBuilder value={value} onChange={onChange} />
      </NoticeProvider>
    );
    const { rerender } = render(view());
    fireEvent.click(screen.getByRole("button", { name: "Date" }));
    fireEvent.click(screen.getByRole("button", { name: "Add another date rule" }));
    const starts = screen.getAllByLabelText("Start");
    expect(starts).toHaveLength(2);
    fireEvent.change(starts[1], { target: { value: "2019-06-14" } });
    rerender(view());
    // Still Between: the End field of the new rule stays.
    fireEvent.change(screen.getAllByLabelText("End")[1], { target: { value: "2019-06-21" } });
    expect(value.root.items).toHaveLength(2);
    expect(value.root.items[1]).toMatchObject({ join: "and", node: { kind: "date_window", ranges: [{ start: "2019-06-14", end: "2019-06-21" }] } });
  });
});

describe("Reads as", () => {
  it("reads groups in brackets with and / or, as the board", () => {
    const g = (items: FilterRule[], join: "and" | "or") => ({ type: "group" as const, negate: false, items: items.map((node, i) => ({ join: i ? join : ("and" as const), node })) });
    const f: Filter = {
      ...makeFilter(),
      root: {
        type: "group",
        negate: false,
        items: [
          { join: "and", node: g([{ type: "rule", kind: "date_window", ranges: [{ start: "2019-06-14", end: "2019-06-21" }] }, { type: "rule", kind: "tag", negate: true, tag_paths: ["Family"] }], "and") },
          { join: "and", node: g([{ type: "rule", kind: "rating", number_ranges: [{ min: 4, max: null }] }, { type: "rule", kind: "favourite" }], "or") },
        ],
      },
    };
    expect(filterSentence(f)).toBe("(Date is 14 to 21 June 2019, and Tags is not Family) and (Rating is 4 stars or more, or Favourite is yes)");
    expect(filterSentence(makeFilter())).toBe("Every photo");
  });
});
