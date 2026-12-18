/** Suggestions under the search field (CC-064): a tag that sits in two trees is offered twice, each with its
 * whole path, so the operator picks the one they mean. */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { NoticeProvider } from "../state/notices";
import { fakeEngine, type FakeEngine } from "../test/fakeEngine";
import { TopBar } from "./TopBar";

let engine: FakeEngine;
beforeEach(() => {
  engine = fakeEngine(3);
  engine.on("filters/find_search_suggestions", (p) => {
    const t = String(p.text).toLowerCase();
    const all = [
      { kind: "tag", label: "Tag: My Homes › NH", count: 4, rule: { type: "rule", kind: "tag", tag_paths: ["My Homes|NH"] }, filter_id: null },
      { kind: "tag", label: "Tag: Paintball › NH", count: 2, rule: { type: "rule", kind: "tag", tag_paths: ["Paintball|NH"] }, filter_id: null },
    ];
    const items = t === "nh" ? all : t === "my homes/nh" ? all.slice(0, 1) : [];
    return { items, next_cursor: "", total: items.length };
  });
});
afterEach(() => engine.restore());

describe("search suggestions", () => {
  it("offers each tree's NH on its own line and picks the one clicked", async () => {
    const onPick = vi.fn();
    render(
      <NoticeProvider>
        <TopBar active="photos" onPlace={vi.fn()} onSettings={vi.fn()} onHelp={vi.fn()} onSearch={vi.fn()} onPick={onPick} />
      </NoticeProvider>,
    );
    const box = screen.getByLabelText("Search photos, tags, albums and folders");
    fireEvent.change(box, { target: { value: "NH" } });
    const list = await screen.findByRole("listbox", { name: "Suggestions" });
    expect(within(list).getAllByRole("option").map((o) => o.textContent)).toEqual(["Tag: My Homes › NH4", "Tag: Paintball › NH2"]);
    fireEvent.click(within(list).getByRole("button", { name: /Paintball › NH/ }));
    expect(onPick).toHaveBeenCalledWith(expect.objectContaining({ label: "Tag: Paintball › NH" }));
    expect(screen.queryByRole("listbox")).toBeNull();

    fireEvent.change(box, { target: { value: "My Homes/NH" } });
    await waitFor(() => expect(within(screen.getByRole("listbox")).getAllByRole("option")).toHaveLength(1));
  });
});
