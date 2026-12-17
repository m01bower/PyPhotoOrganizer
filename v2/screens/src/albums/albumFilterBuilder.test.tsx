import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { makeFilter } from "../api/filters";
import type { AlbumNode, DraftChange, Filter, FilterRule } from "../api/types";
import { NoticeArea, NoticeProvider } from "../state/notices";
import { FakeError, fakeEngine, type FakeEngine } from "../test/fakeEngine";
import { AlbumEditor } from "./AlbumEditor";

const page = <T,>(items: T[]) => ({ items, next_cursor: "", total: items.length });

function album(album_id: number, name: string, parent: AlbumNode | null, extra: Partial<AlbumNode> = {}): AlbumNode {
  return {
    album_id,
    name,
    parent_id: parent?.album_id ?? null,
    membership: "hand_picked",
    filter_id: null,
    scope: null,
    group_by: [],
    write_tags: true,
    is_protected: false,
    is_pinned: false,
    export_enabled: false,
    export_shape: "one_folder",
    target_type: null,
    owner_id: 1,
    photo_count: 2,
    has_children: false,
    path: [...(parent?.path ?? []), name],
    ...extra,
  };
}

const rating4: FilterRule = { type: "rule", kind: "rating", number_ranges: [{ min: 4, max: 5 }] } as FilterRule;
let engine: FakeEngine;
let draftChanges: DraftChange[];
let saved: { filter_id: number; name: string; is_system: boolean; used_in_count: number; filter: Filter }[];

beforeEach(() => {
  engine = fakeEngine(6);
  draftChanges = [];
  const italy = album(3, "Italy", null, { has_children: true });
  const albums = [italy, album(4, "Rome", italy), album(5, "Best of", italy, { membership: "filter", filter_id: 8, scope: "album", write_tags: false })];
  saved = [
    { filter_id: 7, name: "4 stars or more", is_system: false, used_in_count: 0, filter: makeFilter([rating4]) },
    { filter_id: 8, name: "Best of", is_system: false, used_in_count: 1, filter: makeFilter([rating4]) },
  ];
  engine.on("albums/list_albums", (p) => page(albums.filter((a) => a.parent_id === (p.parent_id ?? null))));
  engine.on("filters/list_saved_filters", () => page(saved.map(({ filter: _f, ...s }) => ({ ...s, description: null }))));
  engine.on("filters/get_saved_filter", (p) => ({ ...saved.find((s) => s.filter_id === p.filter_id)!, description: null, group_by: [], sort: [] }));
  engine.on("filters/create_saved_filter", (p) => {
    if (saved.some((s) => s.name === p.name)) throw new FakeError(409, "CONFLICT", "That name is taken.");
    const f = { filter_id: 20 + saved.length, name: String(p.name), is_system: false, used_in_count: 0, filter: p.filter as Filter };
    saved.push(f);
    return { ...f, description: null, group_by: [], sort: [] };
  });
  engine.on("filters/update_saved_filter", (p) => ({ saved_filter: { ...saved.find((s) => s.filter_id === p.filter_id)!, filter: p.filter }, job_id: null }));
  engine.on("filters/preview_filter", (p) => {
    const n = (p.filter as Filter).root.items.length;
    return { count: n ? 3 : 6, description: n ? "Favourite" : "Every photo" };
  });
  engine.on("albums/list_album_drafts", () => page([]));
  engine.on("albums/create_album_draft", () => ({ draft_id: "d1", changes: [], created: "now" }));
  engine.on("albums/add_album_draft_change", (p) => {
    draftChanges = [...draftChanges, { ...(p.change as DraftChange), seq: draftChanges.length + 1, created: "now" }];
    return { draft_id: "d1", changes: draftChanges, created: "now" };
  });
  engine.on("albums/preview_album_draft", () => ({ draft_id: "d1", changes: [], can_write: true, photo_count: 0, photo_ids: [] }));
});
afterEach(() => engine.restore());

function editor() {
  render(
    <NoticeProvider>
      <AlbumEditor onClose={vi.fn()} onChanged={vi.fn()} onOpenLarge={vi.fn()} />
      <NoticeArea />
    </NoticeProvider>,
  );
}

async function pick(name: string) {
  const tree = await screen.findByRole("tree", { name: "Album tree" });
  fireEvent.click(await within(tree).findByText(name));
}

describe("building a filter album's filter in the album editor", () => {
  it("builds one from nothing with the Filter window's rules and a live count, saves it with the album", async () => {
    editor();
    await pick("Rome");
    fireEvent.click(screen.getByRole("radio", { name: /Filter/ }));
    fireEvent.click((await screen.findAllByRole("button", { name: /Build a new filter here/ }))[0]);
    const dialog = await screen.findByRole("dialog", { name: "Filter for Rome" });
    expect(within(dialog).getByLabelText("Start from")).toHaveValue("");
    expect(await within(dialog).findByText(/6 photos match in the whole archive/)).toBeInTheDocument();

    // Empty is refused, with a reason.
    fireEvent.click(within(dialog).getByRole("button", { name: "Use for Rome" }));
    expect(await screen.findByText(/Add at least one rule/)).toBeInTheDocument();

    // The same rule lines as the Filter window: Marks › Favourite › Yes.
    fireEvent.click(within(dialog).getByRole("button", { name: "Favourite" }));
    fireEvent.click(within(dialog).getByRole("button", { name: "Yes" }));
    expect(within(within(dialog).getByLabelText("Your filter")).getByText("Favourite")).toBeInTheDocument();
    expect(await within(dialog).findByText(/3 photos match in the whole archive/)).toBeInTheDocument();
    expect(within(dialog).getAllByText("Favourite").length).toBeGreaterThan(0);

    fireEvent.click(within(dialog).getByRole("button", { name: "Use for Rome" }));
    await waitFor(() => expect(engine.callsTo("filters/create_saved_filter")).toHaveLength(1));
    const made = engine.callsTo("filters/create_saved_filter")[0];
    expect(made.name).toBe("Rome");
    expect((made.filter as Filter).root.items[0].node).toMatchObject({ kind: "favourite" });
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Filter for Rome" })).toBeNull());

    // The new filter is the album's; where it looks is still to choose, then it waits in the draft.
    await waitFor(() => expect(screen.getByRole("button", { name: "Saved filter" })).toHaveTextContent("Rome"));
    fireEvent.click(screen.getByRole("radio", { name: /The whole archive/ }));
    await waitFor(() =>
      expect(engine.callsTo("albums/add_album_draft_change")).toEqual([
        { draft_id: "d1", change: { change_type: "convert", album_ref: "4", payload: { membership: "filter", filter_id: saved.at(-1)!.filter_id, scope: "archive" } } },
      ]),
    );
  });

  it("starts from a saved filter, and picks a free name when the album's name is taken", async () => {
    saved.push({ filter_id: 9, name: "Rome", is_system: false, used_in_count: 2, filter: makeFilter() });
    editor();
    await pick("Rome");
    fireEvent.click(screen.getByRole("radio", { name: /Filter/ }));
    fireEvent.click((await screen.findAllByRole("button", { name: /Build a new filter here/ }))[0]);
    const dialog = await screen.findByRole("dialog", { name: "Filter for Rome" });
    fireEvent.change(await within(dialog).findByLabelText("Start from"), { target: { value: "7" } });
    expect(await within(within(dialog).getByLabelText("Your filter")).findByText("Rating")).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "Use for Rome" }));
    await waitFor(() => expect(engine.callsTo("filters/create_saved_filter").map((c) => c.name)).toEqual(["Rome (album)"]));
    expect(engine.callsTo("filters/create_saved_filter")[0].filter).toEqual(makeFilter([rating4]));
  });

  it("changes the album's own filter in place instead of making another", async () => {
    editor();
    await pick("Best of");
    fireEvent.click(await screen.findByRole("button", { name: "Edit this filter…" }));
    const dialog = await screen.findByRole("dialog", { name: "Filter for Best of" });
    expect(within(dialog).getByLabelText("Start from")).toHaveValue("8");
    await within(within(dialog).getByLabelText("Your filter")).findByText("Rating");
    fireEvent.click(within(dialog).getByRole("button", { name: "Favourite" }));
    fireEvent.click(within(dialog).getByRole("button", { name: "Yes" }));
    fireEvent.click(within(dialog).getByRole("button", { name: "Use for Best of" }));
    await waitFor(() => expect(engine.callsTo("filters/update_saved_filter")).toHaveLength(1));
    expect(engine.callsTo("filters/update_saved_filter")[0]).toMatchObject({ filter_id: 8 });
    expect(engine.callsTo("filters/create_saved_filter")).toEqual([]);
  });

  it("Esc closes the builder, not the album editor", async () => {
    const close = vi.fn();
    render(
      <NoticeProvider>
        <AlbumEditor onClose={close} onChanged={vi.fn()} onOpenLarge={vi.fn()} />
      </NoticeProvider>,
    );
    await pick("Best of");
    fireEvent.click(await screen.findByRole("button", { name: "Edit this filter…" }));
    await screen.findByRole("dialog", { name: "Filter for Best of" });
    fireEvent.keyDown(document.body, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Filter for Best of" })).toBeNull());
    expect(close).not.toHaveBeenCalled();
  });

  it("in a library with no saved filters, + Build a new filter here… makes one, chosen for the new album; Discard takes it back", async () => {
    engine.on("albums/list_albums", () => page([]));
    saved.length = 0;
    saved.push({ filter_id: 1, name: "Needs a date", is_system: true, used_in_count: 0, filter: makeFilter([rating4]) });
    engine.on("filters/delete_saved_filter", (p) => {
      saved = saved.filter((f) => f.filter_id !== p.filter_id);
      return null;
    });
    engine.on("albums/remove_album_draft_change", (p) => {
      draftChanges = draftChanges.filter((c) => c.seq !== p.seq);
      return { draft_id: "d1", changes: draftChanges, created: "now" };
    });
    engine.on("albums/delete_album_draft", () => {
      draftChanges = [];
      return null;
    });
    editor();
    expect(await screen.findByText("No albums yet")).toBeInTheDocument();
    expect(screen.getByText("Make your first album")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Filter album/ }));
    await waitFor(() => expect(engine.callsTo("albums/add_album_draft_change")).toHaveLength(1));
    expect(await screen.findByText("Choose its saved filter")).toBeInTheDocument();

    // The list: the system filters, none of the operator's own yet, and the way to build one.
    fireEvent.click(screen.getByRole("button", { name: "Saved filter" }));
    const list = await screen.findByRole("listbox", { name: "Saved filter" });
    expect(within(list).getByRole("option", { name: /Needs a date/ })).toBeInTheDocument();
    expect(within(list).getByText(/None yet/)).toBeInTheDocument();
    // Yours first (the filters an album is made from), the review lists after, under their own heading.
    const words = list.textContent ?? "";
    expect(words.indexOf("Yours")).toBeLessThan(words.indexOf("Review lists that come with the app"));
    expect(words.indexOf("Review lists that come with the app")).toBeLessThan(words.indexOf("Needs a date"));
    fireEvent.click(within(list).getByRole("option", { name: "+ Build a new filter here…" }));

    const dialog = await screen.findByRole("dialog", { name: "Filter for New album" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Favourite" }));
    fireEvent.click(within(dialog).getByRole("button", { name: "Yes" }));
    // The name is the album's, can be changed, and must not be a saved filter's name in any case.
    expect(within(dialog).getByLabelText("Saved as")).toHaveValue("New album");
    fireEvent.change(within(dialog).getByLabelText("Saved as"), { target: { value: "needs A DATE" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Use for New album" }));
    expect(await screen.findByText(/already called “Needs a date”/)).toBeInTheDocument();
    expect(engine.callsTo("filters/create_saved_filter")).toEqual([]);
    fireEvent.change(within(dialog).getByLabelText("Saved as"), { target: { value: "Favourites" } });
    fireEvent.click(within(dialog).getByRole("button", { name: "Use for New album" }));
    await waitFor(() => expect(engine.callsTo("filters/create_saved_filter").map((c) => c.name)).toEqual(["Favourites"]));
    await waitFor(() => expect(screen.getByRole("button", { name: "Saved filter" })).toHaveTextContent("Favourites"));
    expect(await screen.findByText("Choose where it looks")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("radio", { name: /The whole archive/ }));
    await waitFor(() =>
      expect(engine.callsTo("albums/add_album_draft_change").at(-1)?.change).toEqual({
        change_type: "create",
        album_ref: null,
        payload: { name: "New album", parent_ref: null, membership: "filter", filter_id: saved.at(-1)!.filter_id, scope: "archive" },
      }),
    );
    const made = saved.at(-1)!.filter_id;
    fireEvent.click(screen.getByRole("button", { name: "Discard" }));
    await waitFor(() => expect(engine.callsTo("filters/delete_saved_filter")).toEqual([{ filter_id: made }]));
    expect(await screen.findByText(/Discarded 1 change and the filter “Favourites” built for them/)).toBeInTheDocument();
    expect(saved.map((f) => f.name)).toEqual(["Needs a date"]);
  });

  it("offers the filter from Photo Review, starting the builder from it", async () => {
    render(
      <NoticeProvider>
        <AlbumEditor onClose={vi.fn()} onChanged={vi.fn()} onOpenLarge={vi.fn()} reviewFilter={makeFilter([rating4])} />
        <NoticeArea />
      </NoticeProvider>,
    );
    await pick("Rome");
    fireEvent.click(screen.getByRole("radio", { name: /Filter/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Saved filter" }));
    fireEvent.click(await screen.findByRole("option", { name: "Use the filter from Photo Review" }));
    const dialog = await screen.findByRole("dialog", { name: "Filter for Rome" });
    expect(await within(within(dialog).getByLabelText("Your filter")).findByText("Rating")).toBeInTheDocument();
    expect(within(dialog).getByLabelText("Start from")).toHaveValue("");
    expect(within(dialog).getByText("The filter from Photo Review")).toBeInTheDocument();
  });
});
