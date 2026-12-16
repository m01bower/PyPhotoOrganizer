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
    shown(<FilterBar filter={null} onChange={onChange} onOpenWindow={() => {}} onSaved={() => {}} effective={null} />);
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
      root_id: 9, name: "Anna's phone", kind: "phone", is_reachable: true, last_imported: null, new_photo_count: 3, review_first: false, owner_id,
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
