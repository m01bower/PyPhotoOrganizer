import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ruleValue } from "../api/filters";
import type { FilterRule, ImportSource, Person } from "../api/types";
import { FilterBar } from "../components/FilterBar";
import { RuleEditor } from "../components/RuleEditor";
import { ImportWindow } from "../import/ImportWindow";
import { NoticeArea, NoticeProvider } from "../state/notices";
import { FakeError, fakeEngine, type FakeEngine } from "../test/fakeEngine";
import { PeopleWindow } from "./PeopleWindow";
import { SetOwnerDialog } from "./SetOwnerDialog";
import { loadPeople } from "./people";

const page = <T,>(items: T[]) => ({ items, next_cursor: "", total: items.length });
let engine: FakeEngine;
let people: Person[];

function person(person_id: number, name: string): Person {
  return { person_id, name, is_operator: person_id === 1, created: "2026-12-16T10:00:00Z" };
}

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
  people = [person(1, "Me"), person(2, "Anna")];
  engine.on("settings/list_people", () => people);
  engine.on("settings/add_person", (p) => {
    const name = p.name as string;
    if (people.some((x) => x.name.toLowerCase() === name.toLowerCase())) throw new FakeError(409, "CONFLICT", "someone already has that name");
    const added = person(people.length + 1, name);
    people = [...people, added];
    return added;
  });
  engine.on("settings/update_person", (p) => {
    people = people.map((x) => (x.person_id === p.person_id ? { ...x, name: p.name as string } : x));
    return people.find((x) => x.person_id === p.person_id);
  });
});
afterEach(() => engine.restore());

describe("Settings › People", () => {
  it("lists, adds and renames people", async () => {
    shown(<PeopleWindow onClose={vi.fn()} />);
    const list = await screen.findByRole("list", { name: "People" });
    await waitFor(() => expect(within(list).getByText("Anna")).toBeTruthy());
    expect(within(list).getByText("you")).toBeTruthy();

    fireEvent.change(screen.getByLabelText("New person's name"), { target: { value: "Ben" } });
    fireEvent.click(screen.getByText("Add person"));
    await waitFor(() => expect(within(list).getByText("Ben")).toBeTruthy());
    expect(engine.callsTo("settings/add_person")).toEqual([{ name: "Ben" }]);

    fireEvent.click(within(list).getAllByText("Rename")[0]);
    fireEvent.change(screen.getByLabelText("New name for Me"), { target: { value: "Michael" } });
    fireEvent.click(screen.getByText("Save"));
    await waitFor(() => expect(within(list).getByText("Michael")).toBeTruthy());
    expect(engine.callsTo("settings/update_person")).toEqual([{ person_id: 1, name: "Michael" }]);
  });

  it("says why a name cannot be added", async () => {
    shown(<PeopleWindow onClose={vi.fn()} />);
    fireEvent.click(await screen.findByText("Add person"));
    expect(await screen.findByText(/Type the person's name first/)).toBeTruthy();
    fireEvent.change(screen.getByLabelText("New person's name"), { target: { value: "anna" } });
    fireEvent.click(screen.getByText("Add person"));
    expect(await screen.findByText(/someone already has that name/i)).toBeTruthy();
  });
});

describe("Settings › People: Remove (CC-097)", () => {
  let owned: Record<number, number>;
  beforeEach(() => {
    owned = { 1: 10, 2: 3 };
    engine.on("settings/get_person_use", (p) => ({ person_id: p.person_id, photos: owned[p.person_id as number] ?? 0, sources: 0, shared_albums: 0 }));
    engine.on("settings/remove_person", (p) => {
      const gone = people.find((x) => x.person_id === p.person_id)!;
      people = people.filter((x) => x !== gone);
      return { person: gone, photos_to: (p.photos_to as number | null) ?? 1, photos_moved: owned[gone.person_id] ?? 0, sources_moved: 0, change_id: 5 };
    });
    engine.on("settings/restore_person", (p) => {
      const back = person(p.person_id as number, "Anna");
      people = [...people, back];
      return back;
    });
  });

  it("never offers to remove you", async () => {
    shown(<PeopleWindow onClose={vi.fn()} />);
    const list = await screen.findByRole("list", { name: "People" });
    await waitFor(() => expect(within(list).getByText("Anna")).toBeTruthy());
    expect(within(list).getAllByText("Remove")).toHaveLength(1);
  });

  it("asks who gets the photos, asks twice, removes, and Undo puts the person back", async () => {
    people = [person(1, "Me"), person(2, "Anna"), person(3, "Ben")];
    shown(<PeopleWindow onClose={vi.fn()} />);
    const list = await screen.findByRole("list", { name: "People" });
    await waitFor(() => expect(within(list).getByText("Anna")).toBeTruthy());
    fireEvent.click(within(list).getAllByText("Remove")[0]);
    expect(await screen.findByText(/Anna owns 3 photos\. No photo is deleted/)).toBeTruthy();
    fireEvent.click(screen.getByLabelText("Ben"));
    fireEvent.click(screen.getByText("Next"));
    expect(await screen.findByText(/3 photos will belong to/)).toBeTruthy();
    expect(engine.callsTo("settings/remove_person")).toEqual([]);
    fireEvent.click(screen.getByText("Yes, remove Anna"));
    await waitFor(() => expect(engine.callsTo("settings/remove_person")).toEqual([{ person_id: 2, photos_to: 3 }]));
    expect(await screen.findByText(/Anna is removed\. Their 3 photos belong to Ben now\. No photo was deleted\./)).toBeTruthy();
    fireEvent.keyDown(document.body, { key: "z", ctrlKey: true });
    await waitFor(() => expect(engine.callsTo("settings/restore_person")).toEqual([{ person_id: 2 }]));
  });

  it("someone who owns nothing, such as a person added in Set owner when it then failed, is removed after one Yes", async () => {
    people = [person(1, "Me"), person(2, "Anna"), person(4, "Anan")];
    shown(<PeopleWindow onClose={vi.fn()} />);
    const list = await screen.findByRole("list", { name: "People" });
    await waitFor(() => expect(within(list).getByText("Anan")).toBeTruthy());
    fireEvent.click(within(list).getAllByText("Remove")[1]);
    expect(await screen.findByText(/Remove Anan\? They own no photos/)).toBeTruthy();
    fireEvent.click(screen.getByText("Yes, remove Anan"));
    await waitFor(() => expect(engine.callsTo("settings/remove_person")).toEqual([{ person_id: 4, photos_to: null }]));
  });

  it("a rename can be undone", async () => {
    shown(<PeopleWindow onClose={vi.fn()} />);
    const list = await screen.findByRole("list", { name: "People" });
    await waitFor(() => expect(within(list).getByText("Anna")).toBeTruthy());
    fireEvent.click(within(list).getAllByText("Rename")[1]);
    fireEvent.change(screen.getByLabelText("New name for Anna"), { target: { value: "Ana" } });
    fireEvent.click(screen.getByText("Save"));
    expect(await screen.findByText(/Anna is now called Ana/)).toBeTruthy();
    fireEvent.keyDown(document.body, { key: "z", ctrlKey: true });
    await waitFor(() => expect(engine.callsTo("settings/update_person")).toEqual([{ person_id: 2, name: "Ana" }, { person_id: 2, name: "Anna" }]));
  });
});

describe("Set owner…", () => {
  it("sets the owner of the chosen photos", async () => {
    engine.on("archive/set_photo_owner", (p) => ({ changed: (p.photo_ids as number[]).length, failed: [] }));
    const onDone = vi.fn();
    shown(<SetOwnerDialog ids={[4, 5]} onDone={onDone} onClose={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "Set owner" }));
    expect(await screen.findByText(/Choose whose photos they are first/)).toBeTruthy();
    fireEvent.click(await screen.findByLabelText("Anna"));
    fireEvent.click(screen.getByRole("button", { name: "Set owner" }));
    await waitFor(() => expect(onDone).toHaveBeenCalled());
    expect(engine.callsTo("archive/set_photo_owner")).toEqual([{ photo_ids: [4, 5], person_id: 2 }]);
    expect(await screen.findByText("2 photos now belong to Anna.")).toBeTruthy();
  });

  it("shows the engine's answer when the archive cannot do it yet", async () => {
    shown(<SetOwnerDialog ids={[4]} onDone={vi.fn()} onClose={vi.fn()} />);
    fireEvent.click(await screen.findByLabelText("Anna"));
    fireEvent.click(screen.getByRole("button", { name: "Set owner" }));
    expect(await screen.findByText("Set owner: This part of the app is not built yet.")).toBeTruthy();
  });
});

describe("Whose photos", () => {
  it("picks people for the owner rule and names them on the chip", async () => {
    await loadPeople();
    const onChange = vi.fn();
    shown(<RuleEditor kind="owner" rule={undefined} onChange={onChange} />);
    fireEvent.click(await screen.findByRole("button", { name: "Anna" }));
    expect(onChange).toHaveBeenCalledWith({ type: "rule", kind: "owner", person_ids: [2] });
    const rule: FilterRule = { type: "rule", kind: "owner", person_ids: [1, 2] };
    expect(ruleValue(rule)).toBe("Me or Anna");
    expect(ruleValue({ type: "rule", kind: "photo_ids", photo_ids: [3, 5] })).toBe("2 chosen photos");
  });
});

describe("Whose photos on the filter bar", () => {
  it("is a section of its own: pinned, it opens the owner rule", async () => {
    await loadPeople();
    let shortcuts = ["rule:date_window"];
    engine.on("filters/get_filter_bar_shortcuts", () => ({ shortcuts, is_default: false }));
    engine.on("filters/set_filter_bar_shortcuts", (p) => {
      shortcuts = p.shortcuts as string[];
      return { shortcuts, is_default: false };
    });
    const onChange = vi.fn();
    shown(<FilterBar filter={null} onChange={onChange} onOpenWindow={() => {}} />);
    fireEvent.click(await screen.findByRole("button", { name: "Choose what is on the bar" }));
    const list = await screen.findByRole("dialog", { name: "Choose what is on the bar" });
    const section = within(list).getByRole("checkbox", { name: "Whose photos" });
    expect(section.closest("label")?.className).toContain("section");
    fireEvent.click(section);
    await waitFor(() => expect(engine.callsTo("filters/set_filter_bar_shortcuts")).toEqual([{ shortcuts: ["rule:date_window", "section:whose"] }]));
    fireEvent.click(await screen.findByRole("button", { name: /^Whose photos/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Anna" }));
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ root: expect.objectContaining({ items: [expect.objectContaining({ node: { type: "rule", kind: "owner", person_ids: [2] } })] }) }));
  });
});

describe("the owner of each import source", () => {
  it("shows and changes whose photos a source holds", async () => {
    const src = (owner_id: number): ImportSource => ({
      root_id: 9, name: "Anna's phone", kind: "phone", is_reachable: true, last_imported: null, new_photo_count: 3, review_first: false, owner_id, make_album: false,
    });
    engine.on("imports/list_import_sources", () => page([src(1)]));
    engine.on("imports/set_source_owner", (p) => src(p.person_id as number));
    engine.on("imports/get_import_settings", () => ({ file_endings: [".jpg"], sidecar_extensions: [], import_speed: "normal", skipped_folder_names: [] }));
    engine.on("storage/list_storage_roots", () => page([]));
    engine.on("jobs/list_jobs", () => page([]));
    engine.on("archive/list_waiting_imports", () => page([]));
    engine.on("imports/preview_import", () => ({ sources: [], straight_to_archive: 3, waiting_for_approval: 0, already_imported: 0, skipped: 0, to_import: 3 }));
    shown(<ImportWindow initial="start" onClose={vi.fn()} onShowPhotos={vi.fn()} onOpenUtilities={vi.fn()} />);
    const picker = (await screen.findByLabelText("Whose photos Anna's phone holds")) as HTMLSelectElement;
    await waitFor(() => expect(within(picker).getByText("Anna")).toBeTruthy());
    expect(picker.value).toBe("1");
    fireEvent.change(picker, { target: { value: "2" } });
    await waitFor(() => expect(engine.callsTo("imports/set_source_owner")).toEqual([{ root_id: 9, person_id: 2 }]));
    expect(await screen.findByText(/from now on belong to Anna/)).toBeTruthy();
    expect(((await screen.findByLabelText("Whose photos Anna's phone holds")) as HTMLSelectElement).value).toBe("2");
  });
});

describe("New person… where an owner is picked", () => {
  const src = (owner_id: number): ImportSource => ({
    root_id: 9, name: "Anna's phone", kind: "phone", is_reachable: true, last_imported: null, new_photo_count: 3, review_first: false, owner_id, make_album: false,
  });
  const importScreen = () => {
    engine.on("imports/list_import_sources", () => page([src(1)]));
    engine.on("imports/set_source_owner", (p) => src(p.person_id as number));
    engine.on("imports/get_import_settings", () => ({ file_endings: [".jpg"], sidecar_extensions: [], import_speed: "normal", skipped_folder_names: [] }));
    engine.on("storage/list_storage_roots", () => page([]));
    engine.on("jobs/list_jobs", () => page([]));
    engine.on("archive/list_waiting_imports", () => page([]));
    engine.on("imports/preview_import", () => ({ sources: [], straight_to_archive: 3, waiting_for_approval: 0, already_imported: 0, skipped: 0, to_import: 3 }));
    shown(<ImportWindow initial="start" onClose={vi.fn()} onShowPhotos={vi.fn()} onOpenUtilities={vi.fn()} />);
  };
  const picker = async () => (await screen.findByLabelText("Whose photos Anna's phone holds")) as HTMLSelectElement;
  const typeName = (name: string) => {
    fireEvent.change(screen.getByLabelText("New person's name"), { target: { value: name } });
    fireEvent.click(within(screen.getByRole("group", { name: "New person" })).getByRole("button", { name: "Add" }));
  };

  it("Import: adds the person and makes them the source's owner, everywhere at once", async () => {
    importScreen();
    const p = await picker();
    await waitFor(() => expect(within(p).getByText("New person…")).toBeTruthy());
    fireEvent.change(p, { target: { value: "new" } });
    expect(p.value).toBe("1");
    typeName("  Ben ");
    await waitFor(() => expect(engine.callsTo("imports/set_source_owner")).toEqual([{ root_id: 9, person_id: 3 }]));
    expect(engine.callsTo("settings/add_person")).toEqual([{ name: "Ben" }]);
    expect(await screen.findByText(/from now on belong to Ben/)).toBeTruthy();
    expect(screen.queryByLabelText("New person's name")).toBeNull();
    await waitFor(async () => expect((await picker()).value).toBe("3"));
    // the filter rule, opened after, lists Ben without reloading anything
    shown(<RuleEditor kind="owner" rule={undefined} onChange={vi.fn()} />);
    expect(await screen.findByRole("button", { name: "Ben" })).toBeTruthy();
  });

  it("Import: Cancel leaves the owner as it was", async () => {
    importScreen();
    fireEvent.change(await picker(), { target: { value: "new" } });
    fireEvent.change(screen.getByLabelText("New person's name"), { target: { value: "Ben" } });
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.queryByLabelText("New person's name")).toBeNull();
    expect(engine.callsTo("settings/add_person")).toEqual([]);
    expect(engine.callsTo("imports/set_source_owner")).toEqual([]);
    expect((await picker()).value).toBe("1");
  });

  it("Import: a name already on the list is offered instead of added", async () => {
    importScreen();
    const p = await picker();
    await waitFor(() => expect(within(p).getByText("Anna")).toBeTruthy());
    fireEvent.change(p, { target: { value: "new" } });
    typeName("");
    expect(await screen.findByText("Type the person's name first.")).toBeTruthy();
    typeName("ANNA");
    expect(await screen.findByText("Anna is already on the list.")).toBeTruthy();
    expect(engine.callsTo("settings/add_person")).toEqual([]);
    fireEvent.click(screen.getByRole("button", { name: "Use Anna" }));
    await waitFor(() => expect(engine.callsTo("imports/set_source_owner")).toEqual([{ root_id: 9, person_id: 2 }]));
  });

  it("Import: the engine's refusal is shown in plain words", async () => {
    engine.on("settings/add_person", () => {
      throw new FakeError(400, "INVALID_INPUT", "name: at most 100 characters");
    });
    importScreen();
    fireEvent.change(await picker(), { target: { value: "new" } });
    typeName("Ben");
    expect(await screen.findByText("Adding Ben: At most 100 characters.")).toBeTruthy();
    expect(engine.callsTo("imports/set_source_owner")).toEqual([]);
  });

  it("Set owner…: the new person owns the chosen photos", async () => {
    engine.on("archive/set_photo_owner", (p) => ({ changed: (p.photo_ids as number[]).length, failed: [] }));
    const onDone = vi.fn();
    shown(<SetOwnerDialog ids={[4, 5]} onDone={onDone} onClose={vi.fn()} />);
    fireEvent.click(await screen.findByLabelText("New person…"));
    typeName("Ben");
    await waitFor(() => expect(onDone).toHaveBeenCalled());
    expect(engine.callsTo("settings/add_person")).toEqual([{ name: "Ben" }]);
    expect(engine.callsTo("archive/set_photo_owner")).toEqual([{ photo_ids: [4, 5], person_id: 3 }]);
    expect(await screen.findByText("2 photos now belong to Ben.")).toBeTruthy();
  });

  it("Set owner…: Cancel adds no one and changes nothing", async () => {
    const onDone = vi.fn();
    shown(<SetOwnerDialog ids={[4]} onDone={onDone} onClose={vi.fn()} />);
    fireEvent.click(await screen.findByLabelText("New person…"));
    fireEvent.click(within(screen.getByRole("group", { name: "New person" })).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByLabelText("New person's name")).toBeNull();
    expect(engine.callsTo("settings/add_person")).toEqual([]);
    expect(engine.callsTo("archive/set_photo_owner")).toEqual([]);
    expect(onDone).not.toHaveBeenCalled();
  });

  it("Set owner…: a name taken meanwhile is caught from the engine and offered", async () => {
    engine.on("archive/set_photo_owner", (p) => ({ changed: (p.photo_ids as number[]).length, failed: [] }));
    shown(<SetOwnerDialog ids={[4]} onDone={vi.fn()} onClose={vi.fn()} />);
    fireEvent.click(await screen.findByLabelText("New person…"));
    people = [...people, person(3, "Ben")]; // someone else added Ben; this screen has not reloaded yet
    typeName("ben");
    expect(await screen.findByText("Ben is already on the list.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Use Ben" }));
    await waitFor(() => expect(engine.callsTo("archive/set_photo_owner")).toEqual([{ photo_ids: [4], person_id: 3 }]));
  });

  it("Whose photos rule: adds the person and picks them", async () => {
    await loadPeople();
    const onChange = vi.fn();
    shown(<RuleEditor kind="owner" rule={{ type: "rule", kind: "owner", person_ids: [2] }} onChange={onChange} />);
    fireEvent.click(await screen.findByRole("button", { name: "New person…" }));
    typeName("Ben");
    expect(await screen.findByRole("button", { name: "Ben" })).toBeTruthy();
    expect(onChange).toHaveBeenCalledWith({ type: "rule", kind: "owner", person_ids: [2, 3] });
  });

  it("Whose photos rule: Cancel and an existing name add no one", async () => {
    await loadPeople();
    const onChange = vi.fn();
    shown(<RuleEditor kind="owner" rule={undefined} onChange={onChange} />);
    fireEvent.click(await screen.findByRole("button", { name: "New person…" }));
    fireEvent.click(within(screen.getByRole("group", { name: "New person" })).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByLabelText("New person's name")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "New person…" }));
    typeName("anna");
    expect(await screen.findByText("Anna is already on the list.")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Use Anna" }));
    expect(onChange).toHaveBeenCalledWith({ type: "rule", kind: "owner", person_ids: [2] });
    expect(engine.callsTo("settings/add_person")).toEqual([]);
  });
});
