/**
 * The Albums tab and the album windows (D-44), frame by frame of the approved mockup: the cover wall
 * (2), a smart album (3), changing its rules (4), a new smart album from nothing (5) and built (6), a
 * hand-picked album (7), Save as smart album from Photos (8) and no albums yet (9); plus Who can see
 * it, dragging, Esc, Add to album and the Photos window's ways in.
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { makeFilter } from "../api/filters";
import type { AlbumDetail, AlbumNode, AlbumTarget, Filter } from "../api/types";
import { NoticeArea, NoticeProvider } from "../state/notices";
import { fakeEngine, photo, type FakeEngine } from "../test/fakeEngine";
import { AddToAlbum } from "./AddToAlbum";
import { AlbumsTab, DRAG_ALBUM, DRAG_PHOTOS, type AlbumsStart } from "./AlbumsTab";
import { SaveSmartAlbum } from "./SaveSmartAlbum";

const page = <T,>(items: T[]) => ({ items, next_cursor: "", total: items.length });
const rating = (min: number) => makeFilter([{ type: "rule", kind: "rating", number_ranges: [{ min, max: null }] }]);

function album(album_id: number, name: string, parent: AlbumNode | null, extra: Partial<AlbumNode> = {}): AlbumNode {
  return {
    album_id,
    name,
    parent_id: parent?.album_id ?? null,
    membership: "hand_picked",
    group_by: [],
    write_tags: true,
    is_protected: false,
    is_pinned: false,
    export_enabled: false,
    export_shape: "one_folder",
    target_type: null,
    owner_id: 1,
    photo_count: 2,
    shared_with: [],
    has_children: false,
    path: [...(parent?.path ?? []), name],
    photo_count_with_sub_albums: extra.photo_count ?? 2,
    ...extra,
  };
}

let engine: FakeEngine;
let albums: AlbumNode[];
let rules: Map<number, Filter>;

function treeOf(): AlbumNode[] {
  const grandkids = album(1, "Grandkids", null, { is_pinned: true, shared_with: [2], photo_count: 2310 });
  const italy = album(2, "Italy", null, { has_children: true, is_protected: true, photo_count: 0, photo_count_with_sub_albums: 486 });
  const best = album(3, "Best of Italy", italy, { membership: "filter", write_tags: false, shared_with: [2, 3], photo_count: 24 });
  const venice = album(4, "Venice", italy, { photo_count: 142 });
  const sunsets = album(5, "Sunsets", null, { membership: "filter", write_tags: false, photo_count: 318 });
  const family = album(6, "Family", null, { photo_count: 1940 });
  return [grandkids, italy, best, venice, sunsets, family];
}

function detailOf(a: AlbumNode): AlbumDetail {
  return {
    ...a,
    rules: a.membership === "filter" ? rules.get(a.album_id) ?? rating(4) : null,
    suggest_filter_id: null,
    sort: [],
    tag_mode: "album_path",
    tag_path: null,
    is_folder_tree: false,
    holiday_key: null,
    export_root_id: null,
    target_ref: null,
    copy_name_mode: "archive",
    copy_name_template: null,
    sync_deletions: false,
    photo_count_with_sub_albums: a.photo_count,
    last_refresh: null,
  };
}

function shown(ui: JSX.Element) {
  return render(
    <NoticeProvider>
      {ui}
      <NoticeArea />
    </NoticeProvider>,
  );
}

function tab(start: AlbumsStart = { kind: "wall" }, extra: Partial<Parameters<typeof AlbumsTab>[0]> = {}) {
  const props = { onChanged: vi.fn(), onOpenLarge: vi.fn(), onOpenInPhotos: vi.fn(), ...extra };
  shown(<AlbumsTab start={start} {...props} />);
  return props;
}

function key(k: string) {
  act(() => {
    document.body.dispatchEvent(new KeyboardEvent("keydown", { key: k, bubbles: true }));
  });
}

/** A drag with the given data, as the browser carries it from dragstart to drop. */
function dataTransfer(data: Record<string, string>) {
  return { types: Object.keys(data), getData: (t: string) => data[t] ?? "", setData: vi.fn(), effectAllowed: "" };
}

beforeEach(() => {
  localStorage.clear();
  engine = fakeEngine(6);
  albums = treeOf();
  rules = new Map([[3, rating(4)], [5, makeFilter([{ type: "rule", kind: "tag", tag_paths: ["Sunset"], include_below: false }])]]);
  engine.on("albums/list_albums", (p) => {
    let list = albums.filter((a) => a.parent_id === (p.parent_id ?? null));
    if (p.include_filter_albums === false) list = list.filter((a) => a.membership !== "filter");
    return page(list);
  });
  engine.on("albums/get_album", (p) => detailOf(albums.find((a) => a.album_id === p.album_id)!));
  // Add to album (CC-069): every album with how it takes photos, in the tree's order
  engine.on("albums/list_album_targets", () => {
    const out: AlbumTarget[] = [];
    const walk = (parent: number | null, depth: number) =>
      albums.filter((a) => a.parent_id === parent).forEach((a) => {
        const tags = a.album_id === 5 ? ["Sunset"] : [];
        const none = a.membership === "filter" && !tags.length;
        out.push({ album_id: a.album_id, name: a.name, parent_id: a.parent_id, path: a.path, depth, membership: a.membership, is_folder_tree: false, is_protected: a.is_protected,
          add_by: a.membership === "hand_picked" ? "photos" : tags.length ? "tags" : "none", tags, reason: none ? "Photos join it by its rules (such as dates, places or folders), not by being added." : null });
        walk(a.album_id, depth + 1);
      });
    walk(null, 0);
    return out;
  });
  engine.on("albums/list_album_photos", () => page([photo(1)]));
  engine.on("albums/list_recent_albums", () => page([]));
  engine.on("albums/find_albums", (p) => page(albums.filter((a) => a.name.toLowerCase().includes(String(p.text).toLowerCase()) && a.membership !== "filter")));
  engine.on("settings/list_people", () => [
    { person_id: 1, name: "Michael", is_operator: true, created: "now" },
    { person_id: 2, name: "Anna", is_operator: false, created: "now" },
    { person_id: 3, name: "Sam", is_operator: false, created: "now" },
  ]);
  // The rules decide the count: 3 stars or more finds 31, anything else 24.
  engine.on("filters/list_photos", (p) => {
    const f = p.filter as Filter | null;
    const r = f?.root.items[0]?.node;
    const n = r && r.type === "rule" && r.kind === "rating" && r.number_ranges?.[0]?.min === 3 ? 31 : r && r.type === "rule" && r.kind === "photo_ids" ? 0 : 24;
    return { items: Array.from({ length: Math.min(n, 6) }, (_, i) => photo(i + 1)), next_cursor: "", total: n };
  });
  engine.on("filters/preview_filter", () => ({ count: 318, description: "Tag is Sunset" }));
});
afterEach(() => engine.restore());

describe("the cover wall (frame 2)", () => {
  it("groups albums by what they sit in, with Smart and Shared marks", async () => {
    tab();
    expect(await screen.findByText("All albums")).toBeInTheDocument();
    const pinned = await screen.findByRole("region", { name: "Pinned" });
    expect(within(pinned).getByText("Grandkids")).toBeInTheDocument();
    expect(within(pinned).getByText("Shared")).toBeInTheDocument();
    // a pinned top-level album is shown once, under Pinned
    expect(within(screen.getByRole("region", { name: "Not in a group" })).queryByText("Grandkids")).toBeNull();
    const italy = screen.getByRole("region", { name: "Italy" });
    expect(within(italy).getByText("Best of Italy")).toBeInTheDocument();
    expect(within(italy).getByText("Smart")).toBeInTheDocument();
    // an album that only holds albums counts the photos inside it (CC-021)
    expect(within(italy).getByText(/486 photos/)).toBeInTheDocument();
    const loose = screen.getByRole("region", { name: "Not in a group" });
    expect(within(loose).getByText("Sunsets")).toBeInTheDocument();
    expect(within(loose).getByText("Family")).toBeInTheDocument();
    expect(within(loose).queryByText("Italy")).toBeNull();
    expect(screen.getByRole("button", { name: /New album/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /New smart album/ })).toBeInTheDocument();
  });

  it("the switch shows only smart albums, and Sort orders by photos", async () => {
    tab();
    await screen.findByRole("region", { name: "Pinned" });
    fireEvent.click(screen.getByRole("button", { name: "Smart" }));
    expect(screen.queryByRole("region", { name: "Pinned" })).toBeNull();
    expect(within(screen.getByRole("region", { name: "Not in a group" })).queryByText("Family")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "All" }));
    fireEvent.click(screen.getByRole("button", { name: /Sort/ }));
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Most photos" }));
    const loose = screen.getByRole("region", { name: "Not in a group" });
    const names = [...loose.querySelectorAll(".al-cover")].map((b) => b.textContent);
    expect(names.map((n) => n?.replace(/^\s*(Smart|Shared)*/, ""))).toEqual(["Family 1,940", "Sunsets 318"]);
  });

  it("clicking a cover opens the album; Esc and All albums come back", async () => {
    tab();
    fireEvent.click(await within(await screen.findByRole("region", { name: "Not in a group" })).findByText("Family"));
    expect(await screen.findByLabelText("Album settings")).toBeInTheDocument();
    key("Escape");
    expect(await screen.findByRole("region", { name: "Pinned" })).toBeInTheDocument();
    fireEvent.click(await within(screen.getByRole("region", { name: "Italy" })).findByText("Venice"));
    fireEvent.click(await screen.findByRole("button", { name: /All albums/ }));
    expect(await screen.findByRole("region", { name: "Pinned" })).toBeInTheDocument();
  });

  it("drags an album onto another to put it inside", async () => {
    engine.on("albums/set_album_parent", () => detailOf(albums[5]));
    tab();
    const loose = await screen.findByRole("region", { name: "Not in a group" });
    const target = within(screen.getByRole("region", { name: "Italy" })).getByText("Venice").closest("button")!;
    fireEvent.drop(target, { dataTransfer: dataTransfer({ [DRAG_ALBUM]: "6" }) });
    await waitFor(() => expect(engine.callsTo("albums/set_album_parent")).toEqual([{ album_id: 6, parent_id: 4 }]));
    expect(await screen.findByText(/Moved Family into Venice/)).toBeInTheDocument();
    expect(loose).toBeInTheDocument();
  });
});

describe("a smart album (frames 3 and 4)", () => {
  it("lists albums with kind and count, shows its rules on the filter bar and the right panel in order", async () => {
    tab({ kind: "album", id: 3 });
    const panel = await screen.findByLabelText("Album settings");
    await waitFor(() => expect(within(panel).getByLabelText("Name")).toHaveValue("Best of Italy"));
    expect(within(panel).getByLabelText("Inside")).toHaveValue("2");
    const text = panel.textContent ?? "";
    const order = ["Smart album", "Name", "Inside", "Its rules are the bar above the photos", "Who can see it", "Protect", "Pin", "Export", "Change to hand-picked", "Delete album"];
    const at = order.map((w) => text.indexOf(w));
    expect(at.every((x) => x >= 0)).toBe(true);
    expect([...at].sort((a, b) => a - b)).toEqual(at);
    expect(within(panel).getByText("Anna")).toBeInTheDocument();
    expect(within(panel).getByText(/Sharing to other computers and phones starts with version 4.0/)).toBeInTheDocument();
    // the list on the left: kind and count
    expect(screen.getAllByRole("button", { name: /^Italy/ })[0].textContent).toMatch(/486/);
    const row = screen.getAllByRole("button", { name: /Best of Italy/ })[0];
    expect(row.textContent).toMatch(/Smart/);
    expect(row.textContent).toMatch(/24/);
    // the rules are the filter bar's chips
    expect(await screen.findByText("4 stars or more")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Add a rule/ })).toBeInTheDocument();
    expect(await screen.findByText(/24 photos · inside Italy/)).toBeInTheDocument();
  });

  it("says how many photos it leaves out because they are in Needs review, and shows them (CC-091)", async () => {
    const asked: boolean[] = [];
    engine.on("filters/get_review_counts", (p) => ((p.filter as { include_in_review?: boolean }).include_in_review ? { in_review: 0, waiting: 0 } : { in_review: 5, waiting: 0 }));
    engine.on("filters/list_photos", (p) => {
      asked.push(!!(p.filter as { include_in_review?: boolean } | null)?.include_in_review);
      return { items: [], next_cursor: "", total: 0 };
    });
    tab({ kind: "album", id: 3 });
    expect(await screen.findByText(/5 more are in Needs review\. A smart album leaves them out\./)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Show them too" }));
    await waitFor(() => expect(asked[asked.length - 1]).toBe(true));
    await waitFor(() => expect(screen.queryByText(/more are in Needs review/)).toBeNull());
  });

  it("changing a rule says 31 will match, 7 more than now; Save rules saves this album's rules", async () => {
    engine.on("albums/update_album", (p) => {
      rules.set(3, (p.changes as { rules: Filter }).rules);
      albums[2] = { ...albums[2], photo_count: 31 };
      return detailOf(albums[2]);
    });
    tab({ kind: "album", id: 3 });
    await screen.findByText("4 stars or more");
    fireEvent.click(screen.getByRole("button", { name: "Marks" }));
    const pop = await screen.findByRole("dialog", { name: "Marks" });
    fireEvent.click(within(pop).getByRole("button", { name: "Rating: 3 or more" }));
    fireEvent.click(within(pop).getByRole("button", { name: "Done" }));
    expect(await screen.findByText(/31 will match, 7 more than now\./)).toBeInTheDocument();
    expect(screen.getByText(/31 photos would match, was 24/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Save rules/ }));
    await waitFor(() => expect(engine.callsTo("albums/update_album")).toEqual([{ album_id: 3, changes: { rules: rating(3) } }]));
    await waitFor(() => expect(screen.queryByText(/Nothing changes until you save/)).toBeNull());
    expect(engine.callsTo("filters/update_saved_filter")).toEqual([]);
  });

  it("Cancel puts the rules back; the filter window has no Save", async () => {
    tab({ kind: "album", id: 3 });
    await screen.findByText("4 stars or more");
    fireEvent.click(screen.getByRole("button", { name: "Remove this filter" }));
    expect(await screen.findByText(/Nothing changes until you save/)).toBeInTheDocument();
    expect(screen.getByText("No rules yet")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(await screen.findByText("4 stars or more")).toBeInTheDocument();
    expect(screen.queryByText(/Nothing changes until you save/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: /Add a rule/ }));
    const win = await screen.findByRole("dialog", { name: "Filter" });
    expect(within(win).queryByRole("button", { name: "Save as smart album" })).toBeNull();
    expect(within(win).getByRole("button", { name: "Use these rules" })).toBeInTheDocument();
    expect(engine.callsTo("albums/update_album")).toEqual([]);
  });

  it("taking every rule away and saving keeps a smart album that holds every photo (D-47)", async () => {
    engine.on("albums/update_album", (p) => {
      rules.set(3, (p.changes as { rules: Filter }).rules);
      return detailOf({ ...albums[2], photo_count: 24 });
    });
    tab({ kind: "album", id: 3 });
    await screen.findByText("4 stars or more");
    fireEvent.click(screen.getByRole("button", { name: "Remove this filter" }));
    fireEvent.click(await screen.findByRole("button", { name: /Save rules/ }));
    await waitFor(() => expect(engine.callsTo("albums/update_album")).toEqual([{ album_id: 3, changes: { rules: makeFilter() } }]));
    expect(await screen.findByText("No rules yet: this album holds all 24 photos. Add a rule above to narrow it.")).toBeInTheDocument();
  });

  it("Esc with unsaved rules says to save or cancel first", async () => {
    tab({ kind: "album", id: 3 });
    await screen.findByText("4 stars or more");
    fireEvent.click(screen.getByRole("button", { name: "Remove this filter" }));
    await screen.findByText(/Nothing changes until you save/);
    key("Escape");
    expect(await screen.findByText(/changed but not saved: Save rules or Cancel first/)).toBeInTheDocument();
  });

  it("Change to hand-picked keeps its photos after asking; a protected album says why it can't be deleted", async () => {
    engine.on("albums/set_album_membership", () => detailOf({ ...albums[2], membership: "hand_picked" }));
    tab({ kind: "album", id: 3 });
    const panel = await screen.findByLabelText("Album settings");
    fireEvent.click(await within(panel).findByRole("button", { name: "Change to hand-picked" }));
    const dlg = await screen.findByRole("dialog", { name: "Change to hand-picked" });
    expect(dlg.textContent).toMatch(/keeps the 24 photos/);
    fireEvent.click(within(dlg).getByRole("button", { name: "Change to hand-picked" }));
    await waitFor(() => expect(engine.callsTo("albums/set_album_membership")).toEqual([{ album_id: 3, membership: "hand_picked" }]));
  });

  it("with no rules it shows every photo, as All photos does, and says so above them (D-47)", async () => {
    rules.set(5, makeFilter());
    const props = tab({ kind: "album", id: 5 });
    expect(await screen.findByText("No rules yet: this album holds all 24 photos. Add a rule above to narrow it.")).toBeInTheDocument();
    expect(screen.getByText("No rules yet")).toBeInTheDocument();               // the bar above
    expect(screen.queryByText(/Pick what it holds/)).toBeNull();
    // the grid asks for All photos: no rule, photos still in review included
    await waitFor(() => expect(engine.callsTo("filters/list_photos").some((p) => JSON.stringify(p.filter) === JSON.stringify({ ...makeFilter(), include_in_review: true }))).toBe(true));
    await waitFor(() => expect(document.querySelectorAll(".al-grid [data-photo-id]").length).toBeGreaterThan(0));
    expect(screen.getByText(/^24 photos/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Open in Photos/ }));
    expect(props.onOpenInPhotos).toHaveBeenCalledWith(expect.objectContaining({ album_id: 5 }), { ...makeFilter(), include_in_review: true });
  });

  it("Open in Photos hands over the album and its rules", async () => {
    const props = tab({ kind: "album", id: 3 });
    fireEvent.click(await screen.findByRole("button", { name: /Open in Photos/ }));
    expect(props.onOpenInPhotos).toHaveBeenCalledWith(expect.objectContaining({ album_id: 3 }), rating(4));
  });
});

describe("a new smart album (frames 5 and 6)", () => {
  it("starts with an empty bar holding every photo, and the Name empty with focus; Create makes it with no rules (D-47)", async () => {
    engine.on("albums/create_album", () => {
      const a = album(9, "Beach days", null, { membership: "filter", photo_count: 24 });
      albums = [...albums, a];
      rules.set(9, makeFilter());
      return detailOf(a);
    });
    tab({ kind: "new", smart: true });
    const panel = await screen.findByLabelText("Album settings");
    const name = within(panel).getByLabelText("Name");
    await waitFor(() => expect(name).toHaveFocus());
    expect(name).toHaveValue("");
    expect(screen.getByText("No rules yet")).toBeInTheDocument();
    expect(screen.getByText(/Click a word in the row above/)).toBeInTheDocument();
    expect(screen.queryByText(/Pick what it holds/)).toBeNull();
    // no rules yet holds every photo: the grid is All photos, with its count
    expect(await screen.findByText(/24 photos: every photo\./)).toBeInTheDocument();
    expect(screen.getByText(/new smart album · 24 photos/)).toBeInTheDocument();
    expect(engine.callsTo("filters/list_photos").some((p) => JSON.stringify(p.filter) === JSON.stringify({ ...makeFilter(), include_in_review: true }))).toBe(true);
    expect(screen.queryByText(/could not be loaded/)).toBeNull();
    expect(screen.getAllByText("Untitled smart album").length).toBeGreaterThan(0);
    expect(within(panel).getByLabelText("Inside")).toHaveValue("");
    expect(within(panel).getByText("You")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Create smart album/ }));
    expect(await screen.findByText(/Type a name for the smart album first/)).toBeInTheDocument();
    fireEvent.change(name, { target: { value: "Beach days" } });
    fireEvent.click(screen.getByRole("button", { name: /Create smart album/ }));
    await waitFor(() =>
      expect(engine.callsTo("albums/create_album")).toEqual([
        { album: { name: "Beach days", parent_id: null, membership: "filter", rules: makeFilter(), group_by: [], is_protected: false, is_pinned: false } },
      ]),
    );
    expect(await screen.findByText(/Made the smart album Beach days with 24 photos/)).toBeInTheDocument();
  });

  it("shows live results as rules are added, and Create makes it with its own rules and the people", async () => {
    const photos = rating(4);
    engine.on("albums/create_album", (p) => {
      const a = album(9, "Beach days", null, { membership: "filter", photo_count: 24 });
      albums = [...albums, a];
      rules.set(9, (p.album as { rules: Filter }).rules);
      return detailOf(a);
    });
    engine.on("albums/set_album_shared_with", (p) => detailOf({ ...albums.at(-1)!, shared_with: p.person_ids as number[] }));
    tab({ kind: "new", smart: true }, { photosFilter: photos });
    fireEvent.click(await screen.findByRole("button", { name: "Start from the search in Photos" }));
    expect(await screen.findByText("4 stars or more")).toBeInTheDocument();
    expect(await screen.findByText(/24 photos match\./)).toBeInTheDocument();
    expect(screen.getByText(/New ones that match join by themselves/)).toBeInTheDocument();
    const panel = screen.getByLabelText("Album settings");
    fireEvent.change(within(panel).getByLabelText("Name"), { target: { value: "Beach days" } });
    expect(await screen.findByText(/new smart album · 24 photos/)).toBeInTheDocument();
    fireEvent.click(within(panel).getByRole("button", { name: /Add person/ }));
    fireEvent.click(await screen.findByRole("button", { name: /Anna/ }));
    fireEvent.click(screen.getByRole("button", { name: /Create smart album/ }));
    await waitFor(() =>
      expect(engine.callsTo("albums/create_album")).toEqual([
        { album: { name: "Beach days", parent_id: null, membership: "filter", rules: photos, group_by: [], is_protected: false, is_pinned: false } },
      ]),
    );
    await waitFor(() => expect(engine.callsTo("albums/set_album_shared_with")).toEqual([{ album_id: 9, person_ids: [2] }]));
    expect(engine.callsTo("filters/create_saved_filter")).toEqual([]);
  });

  it("Cancel goes back to the cover wall without making anything", async () => {
    tab({ kind: "new", smart: true });
    await screen.findByText("No rules yet");
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(await screen.findByRole("region", { name: "Pinned" })).toBeInTheDocument();
    expect(engine.callsTo("albums/create_album")).toEqual([]);
  });
});

describe("a hand-picked album (frame 7)", () => {
  it("says how photos get in, takes dragged photos, and offers Change to smart album", async () => {
    engine.on("albums/add_to_album", () => ({ changed: 2, failed: [] }));
    tab({ kind: "album", id: 4 });
    expect(await screen.findByText(/add photos from Photos with Add to album, or drag them here/)).toBeInTheDocument();
    const panel = screen.getByLabelText("Album settings");
    await waitFor(() => expect(within(panel).getByLabelText("Name")).toHaveValue("Venice"));
    expect(panel.textContent).toMatch(/Hand-picked album/);
    // its photos still in review are in it too, as its count says (the list and the grid agree)
    expect(engine.callsTo("filters/list_photos").some((p) => (p.filter as Filter | null)?.include_in_review === true)).toBe(true);
    expect(panel.textContent).not.toMatch(/Its rules are the bar/);
    const family = screen.getAllByRole("button", { name: /Family/ })[0];
    fireEvent.drop(family, { dataTransfer: dataTransfer({ [DRAG_PHOTOS]: "[1,2]" }) });
    await waitFor(() => expect(engine.callsTo("albums/add_to_album")).toEqual([{ album_id: 6, photo_ids: [1, 2] }]));
    // a smart album that picks photos by a tag takes them by giving them its tag (CC-069)
    const sunsets = screen.getAllByRole("button", { name: /Sunsets/ })[0];
    fireEvent.drop(sunsets, { dataTransfer: dataTransfer({ [DRAG_PHOTOS]: "[1]" }) });
    expect(await screen.findByText(/added to Sunsets: they got the tag Sunset/)).toBeInTheDocument();
    expect(engine.callsTo("albums/add_to_album").at(-1)).toEqual({ album_id: 5, photo_ids: [1] });
    // one whose rules can't be met by adding photos says why
    const best = screen.getAllByRole("button", { name: /Best of Italy/ })[0];
    fireEvent.drop(best, { dataTransfer: dataTransfer({ [DRAG_PHOTOS]: "[1]" }) });
    expect(await screen.findByText(/Best of Italy can't take photos: Photos join it by its rules/)).toBeInTheDocument();
    expect(engine.callsTo("albums/add_to_album").length).toBe(2);
    fireEvent.click(within(panel).getByRole("button", { name: "Change to smart album" }));
    expect(await screen.findByText(/When you save, its 142 photos put in by hand are let go/)).toBeInTheDocument();
    expect(screen.getByText("No rules yet")).toBeInTheDocument();
  });

  it("renames when the name is changed, and Protect and Pin save at once", async () => {
    engine.on("albums/update_album", (p) => detailOf({ ...albums[3], name: String((p.changes as { name: string }).name) }));
    engine.on("albums/set_album_pinned", () => detailOf({ ...albums[3], is_pinned: true }));
    tab({ kind: "album", id: 4 });
    const panel = await screen.findByLabelText("Album settings");
    const name = await within(panel).findByDisplayValue("Venice");
    fireEvent.change(name, { target: { value: "Venice 2019" } });
    fireEvent.blur(name);
    await waitFor(() => expect(engine.callsTo("albums/update_album")).toEqual([{ album_id: 4, changes: { name: "Venice 2019" } }]));
    fireEvent.click(within(panel).getByRole("switch", { name: /Pin/ }));
    await waitFor(() => expect(engine.callsTo("albums/set_album_pinned")).toEqual([{ album_id: 4, pinned: true }]));
  });
});

describe("the right panel's Export (CC-025)", () => {
  it("Refresh shows its preview first and removes only the files confirmed there; the setting keeps the folder exactly like the album", async () => {
    let sync = true;
    engine.on("albumexport/get_album_export", () => ({
      album_id: 4, enabled: true, target_type: "folder", target_name: "Frame SD card", shape: "one_folder", copy_name_mode: "archive",
      copy_name_template: null, sync_deletions: sync, new: 2, changed: 0, gone: 0, exported_count: 4, last_refresh: null, last_rebuild: null,
    }));
    engine.on("albumexport/update_album_export", (p) => {
      sync = Boolean((p.changes as { sync_deletions?: boolean }).sync_deletions);
      return { album_id: 4, enabled: true, target_type: "folder", target_name: "Frame SD card", shape: "one_folder", copy_name_mode: "archive",
        copy_name_template: null, sync_deletions: sync, new: 2, changed: 0, gone: 0, exported_count: 4, last_refresh: null, last_rebuild: null };
    });
    engine.on("albumexport/preview_copy_names", () => ({ sample: [], clashes: 0 }));
    engine.on("albumexport/preview_refresh_export", () => ({ add: 2, replace: 0, remove: 1, missing: 0, extra_files: ["notes.txt"], left_alone: [], mirror: true }));
    engine.on("albumexport/start_refresh_export", () => 11);
    engine.on("jobs/get_job", () => ({ job_id: 11, type: "export_album", state: "succeeded", progress_done: 3, progress_total: null, message: null,
      result: { added: 2, replaced: 0, removed: 2 }, errors: [], created: "", started: "", finished: "" }));
    tab({ kind: "album", id: 4 });
    const panel = await screen.findByLabelText("Album settings");
    fireEvent.click(await within(panel).findByRole("button", { name: /Set up export/ }));
    expect(await screen.findByLabelText("Keep the folder exactly like the album")).toBeChecked();
    fireEvent.click(screen.getByRole("button", { name: /^Refresh$/ }));
    const preview = await screen.findByRole("dialog", { name: "Refresh the copies" });
    expect(within(preview).getByText("notes.txt")).toBeInTheDocument();
    expect(engine.callsTo("albumexport/start_refresh_export")).toEqual([]);
    fireEvent.click(within(preview).getByRole("button", { name: "Refresh and remove 1 file" }));
    await waitFor(() => expect(engine.callsTo("albumexport/start_refresh_export")).toEqual([{ album_id: 4, remove_files: ["notes.txt"] }]));
  });
});

describe("export of a smart album with no rules (D-47, CC-042)", () => {
  it("says plainly it holds every photo when export is set up, by the sync setting, and in the Refresh preview; it still goes ahead", async () => {
    rules.set(5, makeFilter());
    const all = { photos: 80, bytes: 3 * 1024 ** 3 };
    let enabled = false;
    const exp = () => ({
      album_id: 5, enabled, target_type: enabled ? "folder" : null, target_name: enabled ? "Frame SD card" : null, shape: "one_folder", copy_name_mode: "archive",
      copy_name_template: null, sync_deletions: true, new: enabled ? 80 : 0, changed: 0, gone: 0, exported_count: 0, last_refresh: null, last_rebuild: null, no_rules: all, upright: false,
    });
    engine.on("albumexport/get_album_export", exp);
    engine.on("albumexport/update_album_export", () => {
      enabled = true;
      return exp();
    });
    engine.on("albumexport/preview_copy_names", () => ({ sample: [], clashes: 0 }));
    engine.on("albumexport/preview_refresh_export", () => ({ add: 80, replace: 0, remove: 0, missing: 0, extra_files: [], left_alone: [], mirror: true, no_rules: all }));
    engine.on("albumexport/start_refresh_export", () => 11);
    engine.on("jobs/get_job", () => ({ job_id: 11, type: "export_album", state: "succeeded", progress_done: 80, progress_total: null, message: null,
      result: { added: 80, replaced: 0, removed: 0 }, errors: [], created: "", started: "", finished: "" }));
    const words = "This smart album has no rules, so it holds all 80 photos (3.0 GB). Add a rule first if you only want some.";
    tab({ kind: "album", id: 5 });
    const panel = await screen.findByLabelText("Album settings");
    fireEvent.click(await within(panel).findByRole("button", { name: /Set up export/ }));
    await waitFor(() => expect(screen.getAllByRole("button", { name: /Set up export/ }).length).toBe(2));
    fireEvent.click(screen.getAllByRole("button", { name: /Set up export/ })[1]);
    expect(await screen.findByText(words)).toBeInTheDocument();               // starting the export
    fireEvent.click(screen.getByRole("radio", { name: "Google Photos album" }));
    expect(await screen.findByLabelText("Keep the folder exactly like the album")).toBeInTheDocument();
    expect(screen.getByText(words)).toBeInTheDocument();                      // beside the sync setting
    fireEvent.click(screen.getByRole("button", { name: /^Refresh$/ }));
    const preview = await screen.findByRole("dialog", { name: "Refresh the copies" });
    expect(within(preview).getByText(words)).toBeInTheDocument();
    const go = within(preview).getByRole("button", { name: "Refresh" });
    expect(go).not.toBeDisabled();                                            // a warning, never a block
    fireEvent.click(go);
    await waitFor(() => expect(engine.callsTo("albumexport/start_refresh_export")).toEqual([{ album_id: 5 }]));
  });
});

describe("who can see it", () => {
  it("removes a person with ×, and New person… adds one and shares with them", async () => {
    engine.on("albums/set_album_shared_with", (p) => detailOf({ ...albums[2], shared_with: p.person_ids as number[] }));
    engine.on("settings/add_person", (p) => ({ person_id: 7, name: p.name, is_operator: false, created: "now" }));
    tab({ kind: "album", id: 3 });
    const panel = await screen.findByLabelText("Album settings");
    fireEvent.click(await within(panel).findByRole("button", { name: "Stop sharing with Sam" }));
    await waitFor(() => expect(engine.callsTo("albums/set_album_shared_with")).toEqual([{ album_id: 3, person_ids: [2] }]));
    fireEvent.click(within(panel).getByRole("button", { name: /Add person/ }));
    fireEvent.click(await screen.findByRole("button", { name: /New person/ }));
    fireEvent.change(screen.getByLabelText("New person's name"), { target: { value: "Ben" } });
    fireEvent.click(screen.getByRole("button", { name: "Add" }));
    await waitFor(() => expect(engine.callsTo("settings/add_person")).toEqual([{ name: "Ben" }]));
    await waitFor(() => expect(engine.callsTo("albums/set_album_shared_with").at(-1)).toEqual({ album_id: 3, person_ids: [2, 7] }));
  });
});

describe("no albums yet (frame 9)", () => {
  it("explains both kinds and starts either one", async () => {
    albums = [];
    tab();
    expect(await screen.findByRole("heading", { name: "No albums yet" })).toBeInTheDocument();
    expect(screen.getByText("Your albums will be listed here.")).toBeInTheDocument();
    expect(screen.getByText(/set up a search there and press Save as smart album/)).toBeInTheDocument();
    fireEvent.click(screen.getAllByRole("button", { name: /New smart album/ })[1]);
    expect(await screen.findByText("No rules yet")).toBeInTheDocument();
  });

  it("a new album from an empty library is named on the right and made by Create album", async () => {
    albums = [];
    engine.on("albums/create_album", () => {
      const a = album(1, "Holiday", null, { photo_count: 0 });
      albums = [a];
      return detailOf(a);
    });
    engine.on("filters/list_photos", () => page([]));
    tab();
    fireEvent.click((await screen.findAllByRole("button", { name: /^New album/ }))[0]);
    const panel = await screen.findByLabelText("Album settings");
    fireEvent.change(within(panel).getByLabelText("Name"), { target: { value: "Holiday" } });
    fireEvent.click(screen.getByRole("button", { name: /Create album/ }));
    await waitFor(() => expect(engine.callsTo("albums/create_album")).toEqual([{ album: { name: "Holiday", parent_id: null, membership: "hand_picked", is_protected: false, is_pinned: false } }]));
    expect(await screen.findByText(/No photos in this album yet/)).toBeInTheDocument();
  });
});

describe("Save as smart album (frame 8)", () => {
  const sunset: Filter = makeFilter([
    { type: "rule", kind: "tag", tag_paths: ["Sunset"], include_below: false },
    { type: "rule", kind: "date_window", ranges: [{ start: "2019-06-01", end: "2019-08-31" }] },
  ]);
  it("reads the rules as one sentence with today's count, and Create makes the album", async () => {
    engine.on("albums/create_album_from_filter", (p) => detailOf(album(9, String(p.name), null, { membership: "filter", photo_count: 318 })));
    const made = vi.fn();
    shown(<SaveSmartAlbum filter={sunset} onMade={made} onClose={vi.fn()} />);
    expect(await screen.findByText("tagged Sunset")).toBeInTheDocument();
    expect(screen.getByText(/318 photos today, and new ones join by themselves/)).toBeInTheDocument();
    expect(screen.getByLabelText("Inside")).toHaveValue("");
    expect(screen.getByText("Want to choose photos by hand? Select them and pick Add to album.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Create smart album/ }));
    expect(await screen.findByText(/Type a name for the album first/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Summer sunsets" } });
    fireEvent.click(screen.getByRole("button", { name: /Create smart album/ }));
    await waitFor(() => expect(engine.callsTo("albums/create_album_from_filter")).toEqual([{ name: "Summer sunsets", filter: sunset, parent_id: null }]));
    expect(made).toHaveBeenCalled();
  });

  it("offers Update <album>'s rules when the bar came from a smart album", async () => {
    engine.on("albums/update_album", () => detailOf(albums[2]));
    shown(<SaveSmartAlbum filter={sunset} fromAlbum={{ id: 3, name: "Best of Italy" }} onMade={vi.fn()} onClose={vi.fn()} />);
    fireEvent.click(await screen.findByRole("button", { name: /Update Best of Italy’s rules/ }));
    await waitFor(() => expect(engine.callsTo("albums/update_album")).toEqual([{ album_id: 3, changes: { rules: sunset } }]));
  });

  it("with no search on the bar says what to do", async () => {
    shown(<SaveSmartAlbum filter={null} onMade={vi.fn()} onClose={vi.fn()} />);
    fireEvent.click(await screen.findByRole("button", { name: /Create smart album/ }));
    expect(await screen.findByText(/Set up a search on the bar first/)).toBeInTheDocument();
  });
});

describe("Add to album", () => {
  it("lists every album, both kinds, adds the photos not in yet, and Undo takes only those out", async () => {
    engine.on("filters/list_photos", () => page([photo(1)]));
    engine.on("albums/list_photo_albums", (p) => (p.photo_id === 1 ? [{ album_id: 4, path: ["Italy", "Venice"], membership: "hand_picked" }] : []));
    engine.on("albums/add_to_album", () => ({ changed: 1, failed: [] }));
    engine.on("albums/remove_from_album", () => ({ changed: 1, failed: [] }));
    const done = vi.fn();
    shown(<AddToAlbum ids={[1, 2]} onDone={done} onClose={vi.fn()} />);
    const list = await screen.findByRole("tree", { name: "Albums" });
    // a tree like the left panel's, closed at first: the albums inside Italy show once it is opened
    expect(within(list).queryByText("Venice")).toBeNull();
    fireEvent.click(within(list).getByRole("button", { name: "Open Italy" }));
    // smart albums are listed too: one that can't take photos says so, and why when clicked
    expect(within(list).getByText("Best of Italy")).toBeInTheDocument();
    expect(within(list).getByText("Can't take photos")).toBeInTheDocument();
    fireEvent.click(within(list).getByText("Best of Italy"));
    expect(await screen.findByText(/Best of Italy can't take photos/)).toBeInTheDocument();
    fireEvent.click(within(list).getByText("Sunsets"));
    expect(screen.getByText(/these photos get the tag Sunset/)).toBeInTheDocument();
    fireEvent.click(within(list).getByText("Venice"));
    expect(await within(list).findByText("1 of 2 in")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Add 2 photos to Venice" }));
    await waitFor(() => expect(engine.callsTo("albums/add_to_album")).toEqual([{ album_id: 4, photo_ids: [1, 2] }]));
    expect(done).toHaveBeenCalled();
    act(() => void fireEvent.keyDown(window, { key: "z", ctrlKey: true })); // Ctrl+Z: the app's undo
    await waitFor(() => expect(engine.callsTo("albums/remove_from_album")).toEqual([{ album_id: 4, photo_ids: [2] }]));
  });

  it("opens a folder-tree album's folders and puts the photos in the folder chosen", async () => {
    engine.on("albums/list_album_targets", () => [
      { album_id: 9, name: "Family houses", parent_id: null, path: ["Family houses"], depth: 0, membership: "filter", is_folder_tree: true, is_protected: false, add_by: "folder", tags: [], reason: null },
    ]);
    engine.on("albums/list_album_folders", () => [
      { folder: "", name: "Family houses", path: [], depth: 0, photo_count: 0, total_count: 3, cover_photo_id: null, has_children: true, made_here: false },
      { folder: "Italy", name: "Italy", path: ["Italy"], depth: 1, photo_count: 0, total_count: 3, cover_photo_id: null, has_children: true, made_here: false },
      { folder: "Italy/Scans", name: "Scans", path: ["Italy", "Scans"], depth: 2, photo_count: 3, total_count: 3, cover_photo_id: null, has_children: false, made_here: false },
    ]);
    engine.on("albums/set_album_folder", () => ({ changed: 2, added: 2, failed: [], folder: "Italy/Scans", name: "Scans" }));
    engine.on("albums/undo_album_change", () => ({}));
    shown(<AddToAlbum ids={[1, 2]} onDone={vi.fn()} onClose={vi.fn()} />);
    fireEvent.click(await screen.findByRole("button", { name: "Open Family houses" }));
    // the folders come closed too: Italy's Scans shows once Italy is opened
    expect(await screen.findByText("Italy")).toBeInTheDocument();
    expect(screen.queryByText("Scans")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Open Italy" }));
    fireEvent.click(await screen.findByText("Scans"));
    fireEvent.click(screen.getByRole("button", { name: "Put 2 photos in Family houses › Italy › Scans" }));
    await waitFor(() => expect(engine.callsTo("albums/set_album_folder")).toEqual([{ album_id: 9, photo_ids: [1, 2], folder: "Italy/Scans" }]));
    expect(await screen.findByText(/They get its tags; the original files stay where they are/)).toBeInTheDocument();
    act(() => void fireEvent.keyDown(window, { key: "z", ctrlKey: true }));
    await waitFor(() => expect(engine.callsTo("albums/undo_album_change").length).toBe(1));
  });

  it("+ New album makes a hand-picked album inside the one chosen", async () => {
    engine.on("filters/list_photos", () => page([]));
    shown(<AddToAlbum ids={[1]} onDone={vi.fn()} onClose={vi.fn()} />);
    const list = await screen.findByRole("tree", { name: "Albums" });
    fireEvent.click(within(list).getByText("Italy"));
    fireEvent.click(screen.getByRole("button", { name: /New album/ }));
    const dialog = await screen.findByRole("dialog", { name: "New album" });
    await waitFor(() => expect(within(dialog).getByLabelText("Inside")).toHaveValue("2"));
    // a hand-picked album can't go in a smart album, so smart albums are not offered
    expect(within(within(dialog).getByLabelText("Inside")).queryByText(/Best of Italy/)).toBeNull();
  });
});

describe("in Photo Review", () => {
  async function start() {
    render(<App />);
    await screen.findByRole("gridcell", { name: /IMG_1001/ });
  }

  it("has no Saved filters in the sidebar; the Albums tab opens on the cover wall", async () => {
    await start();
    const side = screen.getByRole("navigation", { name: "Sidebar" });
    expect(within(side).queryByText("Saved filters")).toBeNull();
    fireEvent.click(within(screen.getByRole("navigation", { name: "Places" })).getByRole("button", { name: "Albums" }));
    expect(await screen.findByRole("region", { name: "Pinned" })).toBeInTheDocument();
  });

  it("the filter bar's Save as smart album opens under the button", async () => {
    engine.on("filters/get_node_filter", () => makeFilter([{ type: "rule", kind: "favourite" }]));
    await start();
    fireEvent.click(screen.getByRole("button", { name: /Save as smart album/ }));
    const pop = await screen.findByRole("dialog", { name: "Save as smart album" });
    expect(within(pop).getByText("marked favourite")).toBeInTheDocument();
  });

  it("a smart album's Open in Photos puts its rules on the bar, and Save then offers to update them", async () => {
    await start();
    fireEvent.click(within(screen.getByRole("navigation", { name: "Places" })).getByRole("button", { name: "Albums" }));
    fireEvent.click(await within(await screen.findByRole("region", { name: "Italy" })).findByText("Best of Italy"));
    fireEvent.click(await screen.findByRole("button", { name: /Open in Photos/ }));
    expect(await screen.findByText("Best of Italy", { selector: ".grid-title" })).toBeInTheDocument();
    expect(screen.getByText("4 stars or more")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Save as smart album/ }));
    expect(await screen.findByRole("button", { name: /Update Best of Italy’s rules/ })).toBeInTheDocument();
  });

  it("the sidebar's New album opens the Albums tab with a new album", async () => {
    await start();
    fireEvent.click(await within(screen.getByRole("navigation", { name: "Sidebar" })).findByRole("button", { name: /^New album/ }));
    expect(await screen.findByRole("button", { name: /Create album/ })).toBeInTheDocument();
  });
});
