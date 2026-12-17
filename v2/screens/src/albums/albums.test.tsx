import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { makeFilter } from "../api/filters";
import type { AlbumNode, DraftChange, Filter } from "../api/types";
import { NoticeArea, NoticeProvider } from "../state/notices";
import { FakeError, fakeEngine, photo, type FakeEngine } from "../test/fakeEngine";
import { AddToAlbum } from "./AddToAlbum";
import { AlbumEditor } from "./AlbumEditor";
import { NewAlbumDialog } from "./NewAlbumDialog";
import { SaveAsAlbum } from "./SaveAsAlbum";
import { applyDraft, fromNode, scopeOptions, visibleRows } from "./tree";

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

let engine: FakeEngine;
let albums: AlbumNode[];
let draftChanges: DraftChange[];

function treeOf(): AlbumNode[] {
  const events = album(1, "Events", null, { membership: "none", has_children: true, is_protected: true, is_pinned: true });
  const birthday = album(2, "Birthday dinner", events);
  const italy = album(3, "Italy", null, { has_children: true });
  const rome = album(4, "Rome", italy);
  const best = album(5, "Best of", italy, { membership: "filter", filter_id: 7, scope: "album", write_tags: false });
  const family = album(6, "Family", null, { membership: "none" });
  return [events, birthday, italy, rome, best, family];
}

/** The Saved filter box: open its list, choose a filter by name. */
async function chooseSaved(name: string) {
  fireEvent.click(await screen.findByRole("button", { name: "Saved filter" }));
  fireEvent.click(await screen.findByRole("option", { name: new RegExp(`^${name}`) }));
}

function shown(ui: JSX.Element) {
  return render(
    <NoticeProvider>
      {ui}
      <NoticeArea />
    </NoticeProvider>,
  );
}

function ctrlKey(k: string) {
  act(() => {
    document.body.dispatchEvent(new KeyboardEvent("keydown", { key: k, ctrlKey: true, bubbles: true }));
  });
}

beforeEach(() => {
  localStorage.clear();
  engine = fakeEngine(6);
  albums = treeOf();
  draftChanges = [];
  engine.on("albums/list_albums", (p) => {
    let list = albums.filter((a) => a.parent_id === (p.parent_id ?? null));
    if (p.include_filter_albums === false) list = list.filter((a) => a.membership !== "filter");
    return page(list);
  });
  engine.on("albums/list_recent_albums", () => page([albums[3]]));
  engine.on("albums/find_albums", (p) => page(albums.filter((a) => a.name.toLowerCase().includes(String(p.text).toLowerCase()) && a.membership !== "filter")));
  engine.on("filters/list_saved_filters", () => page([{ filter_id: 7, name: "4 stars or more", description: null, is_system: false, used_in_count: 1 }]));
  engine.on("filters/get_saved_filter", () => ({ filter_id: 7, name: "4 stars or more", description: null, is_system: false, used_in_count: 1, filter: makeFilter([{ type: "rule", kind: "rating", number_ranges: [{ min: 4, max: 5 }] }]), group_by: [], sort: [] }));
  engine.on("filters/preview_filter", (p) => {
    const f = p.filter as Filter;
    // In an album: 4; the whole archive: 9.
    return { count: f.root.items.length > 1 ? 4 : 9, description: "Italy, 4 stars or more" };
  });
  engine.on("albums/list_album_drafts", () => page([]));
  engine.on("albums/create_album_draft", () => {
    draftChanges = [];
    return { draft_id: "d1", changes: [], created: "now" };
  });
  engine.on("albums/add_album_draft_change", (p) => {
    const c = p.change as DraftChange;
    draftChanges = [...draftChanges, { ...c, seq: Math.max(0, ...draftChanges.map((d) => d.seq)) + 1, created: "now" }];
    return { draft_id: "d1", changes: draftChanges, created: "now" };
  });
  engine.on("albums/remove_album_draft_change", (p) => {
    draftChanges = draftChanges.filter((c) => c.seq !== p.seq);
    return { draft_id: "d1", changes: draftChanges, created: "now" };
  });
  engine.on("albums/preview_album_draft", () => ({
    draft_id: "d1",
    changes: draftChanges.map((c) => ({ seq: c.seq, description: `${c.change_type} ${c.album_ref ?? ""}`.trim(), effect: c.change_type === "set_settings" ? "5 photos join (4 to 9)" : "", knock_on: [], problem: null })),
    can_write: true,
    photo_count: 2,
    photo_ids: [1, 2],
  }));
  engine.on("albums/delete_album_draft", () => null);
  engine.on("albums/update_albums_from_draft", () => ({ albums_changed: draftChanges.length, created: {}, job_id: null }));
});
afterEach(() => engine.restore());

describe("the draft laid over the tree", () => {
  it("shows new, renamed, moved and deleted albums before Write", () => {
    const base = treeOf().map(fromNode);
    const changes: DraftChange[] = [
      { seq: 1, change_type: "create", album_ref: null, payload: { name: "Venice", parent_ref: "3" }, created: "" },
      { seq: 2, change_type: "rename", album_ref: "4", payload: { name: "Roma" }, created: "" },
      { seq: 3, change_type: "move", album_ref: "2", payload: { parent_ref: "6" }, created: "" },
      { seq: 4, change_type: "delete", album_ref: "3", payload: {}, created: "" },
    ];
    const nodes = applyDraft(base, changes);
    const rows = visibleRows(nodes, new Set());
    const byName = (n: string) => nodes.find((x) => x.name === n)!;
    expect(byName("Venice")).toMatchObject({ isNew: true, parentRef: "3", deleted: true });
    expect(byName("Roma").deleted).toBe(true);
    expect(byName("Birthday dinner").parentRef).toBe("6");
    expect(rows.map((r) => r.node.name)).toEqual(["Events", "Italy", "Roma", "Best of", "Venice", "Family", "Birthday dinner"]);
  });

  it("offers only the whole archive at the top level", () => {
    expect(scopeOptions(null, null).map((o) => o.scope)).toEqual(["archive"]);
    expect(scopeOptions("Rome", "Italy").map((o) => o.note)).toEqual(["Only photos of Rome", "Anywhere in Italy", "Every photo"]);
  });
});

describe("Add to album", () => {
  it("adds the photos not in yet, and Undo takes only those out", async () => {
    engine.on("filters/list_photos", () => page([photo(1)]));
    engine.on("albums/add_to_album", () => ({ changed: 1, failed: [] }));
    engine.on("albums/remove_from_album", () => ({ changed: 1, failed: [] }));
    const done = vi.fn();
    shown(<AddToAlbum ids={[1, 2]} onDone={done} onClose={vi.fn()} />);
    const list = await screen.findByRole("list", { name: "Albums" });
    expect(within(list).queryByText("Best of")).toBeNull(); // filter albums are left out
    expect(screen.getByText(/Filter albums aren't listed/)).toBeInTheDocument();
    fireEvent.click(within(list).getByText("Rome"));
    expect(await within(list).findByText("1 of 2 in")).toBeInTheDocument();
    expect(screen.getByText("Writes the tag Albums › Italy › Rome")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Add 1 photo to Rome" }));
    await waitFor(() => expect(engine.callsTo("albums/add_to_album")).toEqual([{ album_id: 4, photo_ids: [1, 2] }]));
    expect(done).toHaveBeenCalled();
    fireEvent.click(await screen.findByRole("button", { name: "Undo" }));
    await waitFor(() => expect(engine.callsTo("albums/remove_from_album")).toEqual([{ album_id: 4, photo_ids: [2] }]));
  });

  it("an album that only holds albums offers a new album inside it", async () => {
    engine.on("filters/list_photos", () => page([]));
    shown(<AddToAlbum ids={[1]} onDone={vi.fn()} onClose={vi.fn()} />);
    const list = await screen.findByRole("list", { name: "Albums" });
    fireEvent.click(within(list).getByText("Family"));
    fireEvent.click(screen.getByRole("button", { name: "Make a new album inside Family" }));
    const dialog = await screen.findByRole("dialog", { name: "New album" });
    await waitFor(() => expect(within(dialog).getByRole("radio", { name: "Family" })).toHaveAttribute("aria-checked", "true"));
  });

  it("says to choose an album, and finds one by name", async () => {
    shown(<AddToAlbum ids={[1]} onDone={vi.fn()} onClose={vi.fn()} />);
    fireEvent.click(await screen.findByRole("button", { name: "Choose an album" }));
    expect(await screen.findByText(/Choose an album first/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Find an album"), { target: { value: "bir" } });
    expect(await screen.findByText("Events › Birthday dinner", {}, { timeout: 1000 })).toBeInTheDocument();
  });
});

describe("New album", () => {
  it("a filter album waits for where its filter looks, then is made", async () => {
    engine.on("albums/create_album", (p) => ({ ...albums[3], ...(p.album as object), album_id: 9, path: ["Italy", "Sunsets"] }));
    const made = vi.fn();
    shown(<NewAlbumDialog onMade={made} onClose={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Make album" }));
    expect(await screen.findByText("Type a name for the album first.")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Album name"), { target: { value: "Sunsets" } });
    fireEvent.click(await screen.findByRole("radio", { name: "Italy" }));
    fireEvent.click(screen.getByRole("radio", { name: /Filter/ }));
    await chooseSaved("4 stars or more");
    expect(await screen.findByLabelText("Within the parent count")).toHaveTextContent("4");
    expect(screen.getByLabelText("The whole archive count")).toHaveTextContent("9");
    fireEvent.click(screen.getByRole("button", { name: "Choose where its filter looks" }));
    expect(await screen.findAllByText("Choose where its filter looks.")).not.toHaveLength(0);
    expect(engine.callsTo("albums/create_album")).toEqual([]);
    fireEvent.click(screen.getByRole("radio", { name: /Within the whole album/ }));
    fireEvent.click(screen.getByRole("button", { name: "Make album Sunsets" }));
    await waitFor(() =>
      expect(engine.callsTo("albums/create_album")).toEqual([
        { album: { name: "Sunsets", parent_id: 3, membership: "filter", filter_id: 7, scope: "album", write_tags: false } },
      ]),
    );
    expect(made).toHaveBeenCalled();
  });

  it("explains why nothing hand-picked can go inside a filter album", async () => {
    shown(<NewAlbumDialog onMade={vi.fn()} onClose={vi.fn()} />);
    fireEvent.change(screen.getByLabelText("Album name"), { target: { value: "Picks" } });
    fireEvent.click(await screen.findByRole("radio", { name: "Italy › Best of" }));
    fireEvent.click(screen.getByRole("button", { name: "Make album Picks" }));
    expect(await screen.findByText(/only filter albums can go inside it/)).toBeInTheDocument();
  });
});

describe("Save as album", () => {
  it("counts each place before choosing and will not finish until one is chosen", async () => {
    engine.on("albums/create_album_from_filter", (p) => ({ ...albums[4], name: p.name, path: [String(p.name)], photo_count: 9 }));
    const filter = makeFilter([{ type: "rule", kind: "rating", number_ranges: [{ min: 4, max: 5 }] }]);
    shown(<SaveAsAlbum filter={filter} onMade={vi.fn()} onClose={vi.fn()} />);
    await waitFor(() => expect(screen.getByLabelText("Album name")).toHaveValue("Italy, 4 stars or more"));
    expect(await screen.findByLabelText("The whole archive count")).toHaveTextContent("9");
    expect(screen.queryByText("Within the parent")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Choose where its filter looks" }));
    expect(engine.callsTo("albums/create_album_from_filter")).toEqual([]);
    fireEvent.click(screen.getByRole("radio", { name: /The whole archive/ }));
    fireEvent.click(screen.getByRole("button", { name: "Save as album" }));
    await waitFor(() =>
      expect(engine.callsTo("albums/create_album_from_filter")).toEqual([{ name: "Italy, 4 stars or more", filter, parent_id: null, scope: "archive" }]),
    );
    expect(await screen.findByText(/Saved as the filter album/)).toBeInTheDocument();
  });
});

describe("Album editor", () => {
  async function openEditor(onChanged = vi.fn()) {
    shown(<AlbumEditor onClose={vi.fn()} onChanged={onChanged} onOpenLarge={vi.fn()} />);
    const tree = await screen.findByRole("tree", { name: "Album tree" });
    await waitFor(() => expect(engine.callsTo("albums/create_album_draft")).toHaveLength(1));
    return tree;
  }

  it("keeps a new album, named before Write, in the draft, then writes it (Ctrl+S)", async () => {
    const changed = vi.fn();
    const tree = await openEditor(changed);
    fireEvent.click(within(tree).getByText("Rome"));
    fireEvent.click(screen.getByRole("button", { name: "New album" }));
    await waitFor(() => expect(within(tree).getByText("New album")).toBeInTheDocument());
    expect(engine.callsTo("albums/add_album_draft_change")[0]).toEqual({
      draft_id: "d1",
      change: { change_type: "create", album_ref: null, payload: { name: "New album", membership: "hand_picked", parent_ref: "4" } },
    });
    const name = screen.getByLabelText("Album name");
    fireEvent.change(name, { target: { value: "Trastevere" } });
    fireEvent.blur(name);
    await waitFor(() => expect(within(tree).getByText("Trastevere")).toBeInTheDocument());
    // A name given before Write is the new album's own (its "New album" line), not a rename.
    expect(engine.callsTo("albums/add_album_draft_change")[1].change).toEqual({
      change_type: "create",
      album_ref: null,
      payload: { name: "Trastevere", membership: "hand_picked", parent_ref: "4" },
    });
    expect(screen.getByText("1 change not written yet")).toBeInTheDocument();
    ctrlKey("s");
    await waitFor(() => expect(engine.callsTo("albums/update_albums_from_draft")).toEqual([{ draft_id: "d1" }]));
    expect(await screen.findByText(/Written: 1 album changed/)).toBeInTheDocument();
    expect(changed).toHaveBeenCalled();
  });

  it("refuses to delete or move out of a protected album, and says why", async () => {
    const tree = await openEditor();
    fireEvent.click(within(tree).getByText("Birthday dinner"));
    fireEvent.click(screen.getByRole("button", { name: "Delete album" }));
    expect(await screen.findByText("Events is protected, and Birthday dinner is inside it: turn Protect off on Events to delete it.")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Move to"), { target: { value: "top" } });
    expect(await screen.findByText(/turn Protect off on Events to move albums out of it\./)).toBeInTheDocument();
    expect(engine.callsTo("albums/add_album_draft_change")).toEqual([]);
  });

  it("says why and what to do when an album inside a protected album cannot change its kind", async () => {
    const tree = await openEditor();
    fireEvent.click(within(tree).getByText("Birthday dinner"));
    fireEvent.click(screen.getByRole("radio", { name: /^None/ }));
    expect(await screen.findByText("Events is protected, and Birthday dinner is inside it: turn Protect off on Events to change how it gets its photos.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("radio", { name: /^Filter/ }));
    expect(screen.getByRole("radio", { name: /^Hand-picked/ })).toHaveAttribute("aria-checked", "true");
    expect(screen.getAllByText(/turn Protect off on Events to change how it gets its photos/).length).toBeGreaterThan(0);
    expect(engine.callsTo("albums/add_album_draft_change")).toEqual([]);
  });

  it("an album cannot go inside itself, and nothing hand-picked into a filter album", async () => {
    const tree = await openEditor();
    fireEvent.click(within(tree).getByText("Italy"));
    expect(within(screen.getByLabelText("Move to")).queryByText("Italy › Rome")).toBeNull();
    fireEvent.click(within(tree).getByText("Rome"));
    fireEvent.change(screen.getByLabelText("Move to"), { target: { value: "5" } });
    expect(await screen.findByText(/Best of is a filter album: nothing hand-picked can go inside it/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Move to"), { target: { value: "6" } });
    await waitFor(() => expect(engine.callsTo("albums/add_album_draft_change")[0].change).toEqual({ change_type: "move", album_ref: "4", payload: { parent_ref: "6", position: null } }));
  });

  it("making an album a filter album waits for where it looks; Ctrl+Z and Discard take changes back", async () => {
    const tree = await openEditor();
    fireEvent.click(within(tree).getByText("Rome"));
    fireEvent.click(screen.getByRole("radio", { name: /^Filter/ }));
    expect(await screen.findByRole("button", { name: /Choose where “Rome” looks to write/ })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Choose where “Rome” looks to write/ }));
    expect(await screen.findByText(/before writing/)).toBeInTheDocument();
    await chooseSaved("4 stars or more");
    expect(await screen.findByLabelText("Within the parent count")).toHaveTextContent("4");
    fireEvent.click(screen.getByRole("radio", { name: /The whole archive/ }));
    await waitFor(() =>
      expect(engine.callsTo("albums/add_album_draft_change")[0].change).toEqual({ change_type: "convert", album_ref: "4", payload: { membership: "filter", filter_id: 7, scope: "archive" } }),
    );
    expect(await screen.findByRole("button", { name: /Write 1 change/ })).toBeInTheDocument();
    ctrlKey("z");
    await waitFor(() => expect(engine.callsTo("albums/remove_album_draft_change")).toEqual([{ draft_id: "d1", seq: 1 }]));
    fireEvent.click(screen.getByRole("radio", { name: /^None/ }));
    await waitFor(() => expect(screen.getByText("1 change not written yet")).toBeInTheDocument());
    fireEvent.click(screen.getByRole("button", { name: "Discard" }));
    await waitFor(() => expect(engine.callsTo("albums/delete_album_draft")).toEqual([{ draft_id: "d1" }]));
    expect(await screen.findByText(/Discarded 1 change/)).toBeInTheDocument();
  });

  it("a filter album's settings, Protect and Pin, the photos and Ctrl+Z after Write", async () => {
    engine.on("filters/list_photos", () => page([photo(1), photo(2)]));
    engine.on("albums/set_album_pinned", () => ({ ...albums[4], is_pinned: true }));
    engine.on("albums/undo_album_change", () => ({ album_id: 4, action: "rename", old_name: "Rome", new_name: "Roma", old_parent: 3, new_parent: 3, when: "", description: "previously the album Rome" }));
    const tree = await openEditor();
    fireEvent.click(within(tree).getByText("Best of"));
    expect(await screen.findByRole("grid", { name: "Photos in the album" })).toBeInTheDocument();
    expect(screen.getByText("2 photos match")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("switch", { name: "Write as tags" }));
    await waitFor(() => expect(engine.callsTo("albums/add_album_draft_change")[0].change).toEqual({ change_type: "set_settings", album_ref: "5", payload: { write_tags: true } }));
    expect(await screen.findByText("5 photos join (4 to 9)")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("switch", { name: "Pin" }));
    await waitFor(() => expect(engine.callsTo("albums/set_album_pinned")).toEqual([{ album_id: 5, pinned: true }]));
    fireEvent.click(screen.getByRole("button", { name: "Take back change 1" }));
    await waitFor(() => expect(screen.getByText(/Nothing waiting/)).toBeInTheDocument());
    ctrlKey("z");
    await waitFor(() => expect(engine.callsTo("albums/undo_album_change")).toHaveLength(1));
    expect(await screen.findByText(/Undone: previously the album Rome/)).toBeInTheDocument();
  });

  it("arrow keys move through the tree and Delete adds a delete", async () => {
    const tree = await openEditor();
    fireEvent.click(within(tree).getByText("Italy"));
    act(() => {
      document.body.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowDown", bubbles: true }));
    });
    await waitFor(() => expect(screen.getByLabelText("Album name")).toHaveValue("Rome"));
    act(() => {
      document.body.dispatchEvent(new KeyboardEvent("keydown", { key: "Delete", bubbles: true }));
    });
    await waitFor(() => expect(engine.callsTo("albums/add_album_draft_change")[0].change).toEqual({ change_type: "delete", album_ref: "4", payload: {} }));
  });

  it("shows the engine's refusal when Write fails", async () => {
    engine.on("albums/update_albums_from_draft", () => {
      throw new FakeError(409, "CONFLICT", "change 1: the name is taken");
    });
    const tree = await openEditor();
    fireEvent.click(within(tree).getByText("Rome"));
    fireEvent.click(screen.getByRole("button", { name: "New album" }));
    await waitFor(() => expect(screen.getByText("1 change not written yet")).toBeInTheDocument());
    fireEvent.click(screen.getByRole("button", { name: /Write 1 change/ }));
    expect(await screen.findByText(/the name is taken/)).toBeInTheDocument();
  });
});

describe("Album editor, as on the boards", () => {
  async function openEditor() {
    shown(<AlbumEditor onClose={vi.fn()} onChanged={vi.fn()} onOpenLarge={vi.fn()} />);
    const tree = await screen.findByRole("tree", { name: "Album tree" });
    await waitFor(() => expect(engine.callsTo("albums/create_album_draft")).toHaveLength(1));
    return tree;
  }

  it("groups a filter album into sub-albums and says so in the changes", async () => {
    const tree = await openEditor();
    fireEvent.click(within(tree).getByText("Best of"));
    expect(await screen.findByText("Not grouped")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Add a level/ }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Location" }));
    await waitFor(() => expect(engine.callsTo("albums/add_album_draft_change")[0].change).toEqual({ change_type: "set_settings", album_ref: "5", payload: { group_by: ["city"] } }));
    expect(await screen.findByText("Group “Best of” by Location")).toBeInTheDocument();
  });

  it("shows generated sub-albums in italics and makes a separate album from one", async () => {
    albums[4] = { ...albums[4], group_by: ["year"] };
    engine.on("albums/list_generated_sub_albums", () => page([{ keys: ["2019"], label: "2019", count: 3, has_children: false }]));
    engine.on("filters/list_photos", () => page([photo(1)]));
    engine.on("albums/create_album_from_generated", () => ({ ...albums[4], album_id: 9, name: "Best of, 2019", path: ["Italy", "Best of, 2019"], photo_count: 3 }));
    const tree = await openEditor();
    const gen = await within(tree).findByText("2019");
    expect(gen.closest(".al-row")).toHaveClass("al-gen");
    fireEvent.click(gen);
    fireEvent.click(await screen.findByRole("button", { name: "Make a separate album from this" }));
    await waitFor(() => expect(engine.callsTo("albums/create_album_from_generated")).toEqual([{ album_id: 5, keys: ["2019"] }]));
    expect(await screen.findByText(/Made the album Italy › Best of, 2019/)).toBeInTheDocument();
  });

  it("a hand-picked album suggests photos from a filter, and ticked ones join through the draft", async () => {
    engine.on("albums/get_album", (p) => ({ ...albums.find((a) => a.album_id === p.album_id), suggest_filter_id: 7, photo_count_with_sub_albums: 3 }));
    engine.on("filters/list_photos", () => page([photo(3), photo(4)]));
    const tree = await openEditor();
    fireEvent.click(within(tree).getByText("Rome"));
    expect(await screen.findByText("Tags it writes")).toBeInTheDocument();
    expect(await screen.findByText(/2 suggestions from “4 stars or more”/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Tick all" }));
    fireEvent.click(screen.getByRole("button", { name: "Add 2 photos" }));
    await waitFor(() => expect(engine.callsTo("albums/add_album_draft_change")[0].change).toEqual({ change_type: "add_photos", album_ref: "4", payload: { photo_ids: [3, 4] } }));
    expect(await screen.findByText("Add 2 photos to “Rome”")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("switch", { name: "Suggest photos" }));
    await waitFor(() => expect(engine.callsTo("albums/add_album_draft_change")[1].change).toEqual({ change_type: "set_settings", album_ref: "4", payload: { suggest_filter_id: null } }));
  });

  it("finds photos to add", async () => {
    engine.on("filters/list_photos", () => page([photo(5)]));
    const tree = await openEditor();
    fireEvent.click(within(tree).getByText("Rome"));
    fireEvent.click(await screen.findByRole("tab", { name: "Find photos to add" }));
    fireEvent.click(await screen.findByRole("checkbox", { name: "Tick photo 5" }));
    fireEvent.click(screen.getByRole("button", { name: "Add 1 photo to Rome" }));
    await waitFor(() => expect(engine.callsTo("albums/add_album_draft_change")[0].change).toEqual({ change_type: "add_photos", album_ref: "4", payload: { photo_ids: [5] } }));
  });

  it("sets up export inside the album's settings", async () => {
    const exp = { album_id: 4, enabled: false, target_type: null, target_name: null, shape: "one_folder", copy_name_mode: "archive", copy_name_template: null, sync_deletions: true, new: 0, changed: 0, gone: 0, exported_count: 0, last_refresh: null, last_rebuild: null };
    engine.on("albumexport/get_album_export", () => exp);
    engine.on("albumexport/update_album_export", (p) => ({ ...exp, ...(p.changes as object), enabled: true, target_type: "google_photos", target_name: "Rome" }));
    engine.on("albumexport/preview_copy_names", () => ({ sample: [{ photo_id: 1, copy_name: "0001_IMG_1001.jpg" }], clashes: 0 }));
    const tree = await openEditor();
    fireEvent.click(within(tree).getByText("Rome"));
    fireEvent.click(await screen.findByRole("button", { name: "Set up export…" }));
    fireEvent.click(await screen.findByRole("radio", { name: "Google Photos album" }));
    await waitFor(() => expect(engine.callsTo("albumexport/update_album_export")).toEqual([{ album_id: 4, changes: { target_type: "google_photos", enabled: true } }]));
    expect(await screen.findByText(/Since the last Refresh/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Stop exporting" })).toBeInTheDocument();
  });

  it("a new filter album reads as one line until where it looks is chosen", async () => {
    const tree = await openEditor();
    fireEvent.click(within(tree).getByText("Rome"));
    fireEvent.click(screen.getByRole("button", { name: "New album" }));
    await screen.findByText(/New album “New album” in Italy › Rome/);
    fireEvent.click(screen.getByRole("radio", { name: /^Filter/ }));
    await chooseSaved("4 stars or more");
    expect(await screen.findByText("Choose where its filter looks")).toBeInTheDocument();
    expect(screen.getByText("1 change not written yet")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("radio", { name: /Within the parent/ }));
    await waitFor(() => expect(engine.callsTo("albums/remove_album_draft_change")).toEqual([{ draft_id: "d1", seq: 1 }]));
    await waitFor(() => expect(engine.callsTo("albums/add_album_draft_change")[1].change).toEqual({ change_type: "create", album_ref: null, payload: { name: "New album", parent_ref: "4", membership: "filter", filter_id: 7, scope: "parent" } }));
    expect(await screen.findByText("1 change not written yet")).toBeInTheDocument();
  });

  it("a new album inside a protected album switches to Filter and shows the saved filter choice", async () => {
    const tree = await openEditor();
    fireEvent.click(within(tree).getByText("Events"));
    fireEvent.click(screen.getByRole("button", { name: "New album" }));
    await screen.findByText(/New album “New album” in Events/);
    fireEvent.click(screen.getByRole("radio", { name: /^Filter/ }));
    expect(screen.getByRole("radio", { name: /^Filter/ })).toHaveAttribute("aria-checked", "true");
    expect(screen.queryByText(/is protected/)).toBeNull();
    await chooseSaved("4 stars or more");
    fireEvent.click(await screen.findByRole("radio", { name: /Within the parent/ }));
    await waitFor(() => expect(engine.callsTo("albums/add_album_draft_change").at(-1)?.change).toEqual({ change_type: "create", album_ref: null, payload: { name: "New album", parent_ref: "1", membership: "filter", filter_id: 7, scope: "parent" } }));
    expect(within(tree).getByText("New album")).toBeInTheDocument();
    expect(screen.getByRole("radio", { name: /^Filter/ })).toHaveAttribute("aria-checked", "true");
    expect(screen.getByText("1 change not written yet")).toBeInTheDocument();
  });
});

describe("in Photo Review", () => {
  async function start() {
    render(<App />);
    await screen.findByRole("gridcell", { name: /IMG_1001/ });
  }
  // The filter bar's Save › Save as album… (there are no menus; the top bar has plain tabs).
  const saveAsAlbum = () => {
    fireEvent.click(screen.getByRole("button", { name: /^Save$/ }));
    fireEvent.click(screen.getByRole("button", { name: /Save as album/ }));
  };

  it("A opens Add to album for the selection, and asks for photos first", async () => {
    await start();
    act(() => {
      window.dispatchEvent(new KeyboardEvent("keydown", { key: "a", bubbles: true }));
    });
    expect(await screen.findByText(/Choose photos first/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("gridcell", { name: /IMG_1002/ }));
    act(() => {
      window.dispatchEvent(new KeyboardEvent("keydown", { key: "A", bubbles: true }));
    });
    expect(await screen.findByRole("dialog", { name: "Add 1 photo to an album" })).toBeInTheDocument();
    // Keys inside the dialog stay there: D does not mark the photo.
    act(() => {
      screen.getByLabelText("Find an album").dispatchEvent(new KeyboardEvent("keydown", { key: "d", bubbles: true }));
    });
    expect(engine.callsTo("ratings/toggle_red_x")).toEqual([]);
  });

  it("right-click › Add to album…, the sidebar's New album and the Albums tab open their windows", async () => {
    await start();
    fireEvent.contextMenu(screen.getByRole("gridcell", { name: /IMG_1001/ }));
    fireEvent.click(screen.getByRole("button", { name: /^Add to album/ }));
    expect(await screen.findByRole("dialog", { name: "Add 1 photo to an album" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    fireEvent.click(await within(screen.getByRole("navigation", { name: "Sidebar" })).findByRole("button", { name: /^New album/ }));
    expect(await screen.findByRole("dialog", { name: "New album" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    fireEvent.click(within(screen.getByRole("navigation", { name: "Places" })).getByRole("button", { name: "Albums" }));
    expect(await screen.findByRole("dialog", { name: "Albums" })).toBeInTheDocument();
    expect(await screen.findByRole("tree", { name: "Album tree" })).toBeInTheDocument();
  });

  it("the filter bar's Save as album… asks for a filter first", async () => {
    await start();
    saveAsAlbum();
    expect(await screen.findByText(/Set a filter first/)).toBeInTheDocument();
  });

  it("the filter bar's Save as album… saves the filter in use", async () => {
    engine.on("filters/get_node_filter", () => makeFilter([{ type: "rule", kind: "favourite" }]));
    await start();
    saveAsAlbum();
    expect(await screen.findByRole("dialog", { name: "Save as album" })).toBeInTheDocument();
    await waitFor(() => expect(engine.callsTo("filters/preview_filter").at(-1)).toEqual({ filter: makeFilter([{ type: "rule", kind: "favourite" }]) }));
  });
});
