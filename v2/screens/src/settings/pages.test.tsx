import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { ArchiveSettings, AuditReminder, FeatureInfo } from "../api/types";
import { NoticeArea, NoticeProvider } from "../state/notices";
import { FakeError, fakeEngine, type FakeEngine } from "../test/fakeEngine";
import { folderExample, nameExample } from "./GeneralPage";
import { reminderWords } from "./MorePages";
import { aliases, passOn } from "./keyBindings";
import { SettingsWindow, type SettingsPage } from "./SettingsWindow";

let engine: FakeEngine;
let features: FeatureInfo[];
let archive: ArchiveSettings;
let bindings: Record<string, string>;

beforeEach(() => {
  localStorage.clear();
  delete document.documentElement.dataset.accent;
  engine = fakeEngine(3);
  features = [
    { feature: "review_before_archive", on: false, name: "Wait for my approval", note: null },
    { feature: "underwater_fix", on: true, name: "Underwater fix", note: "Downloads a 100 MB depth model the first time it is used" },
    { feature: "write_into_files", on: true, name: "Write changes into files", note: null },
  ];
  archive = {
    organization_template: "{YYYY}/{MM}/{DD}", map_download_detail: true, map_online_detail: true, neighbour_window_minutes: 120,
    neighbour_distance_m: 100, rotate_pixels: false, new_album_export_default: false, album_copies_mode: "live",
  };
  bindings = {};
  engine.on("settings/get_features", () => features);
  engine.on("settings/set_feature", (p) => (features = features.map((f) => (f.feature === p.feature ? { ...f, on: p.on as boolean } : f))));
  engine.on("settings/get_archive_settings", () => archive);
  engine.on("settings/update_archive_settings", (p) => (archive = { ...archive, ...(p.changes as Partial<ArchiveSettings>) }));
  engine.on("settings/get_key_bindings", () => bindings);
  engine.on("settings/set_key_bindings", (p) => (bindings = p.bindings as Record<string, string>));
  engine.on("archive/get_filename_template", () => ({ template: "{year}-{month}-{day}-{hour}{minute}{second}", placeholders: ["year"] }));
  engine.on("settings/list_people", () => [{ person_id: 1, name: "Me", is_operator: true, created: "" }]);
  engine.on("places/list_map_areas", () => ({ items: [{ area_id: "world", name: "World", status: "built_in", size_bytes: 3e9, automatic: false, job_id: null }], next_cursor: "", total: 1 }));
});
afterEach(() => engine.restore());

function open(page: SettingsPage, marks?: { on: boolean; set: (on: boolean) => void }, onPage: (p: SettingsPage) => void = () => undefined) {
  render(
    <NoticeProvider>
      <SettingsWindow page={page} onPage={onPage} theme={{ choice: "dark", setChoice: () => undefined }} marks={marks} onClose={() => undefined} />
      <NoticeArea />
    </NoticeProvider>,
  );
}

describe("a fresh library: pages that point somewhere say so and go there", () => {
  it("Accounts: Google Photos export off says it in plain words and opens Features", async () => {
    engine.on("albumexport/get_google_account", () => {
      throw new FakeError(409, "NOT_AVAILABLE", "The google_photos_export feature is switched off");
    });
    const onPage = vi.fn();
    open("accounts", undefined, onPage);
    expect(await screen.findByText("Google Photos export is off")).toBeInTheDocument();
    expect(screen.queryByText(/google_photos_export/)).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Open Features" }));
    expect(onPage).toHaveBeenCalledWith("features");
  });

  it("Advanced: the change history reminder in plain words, nothing old yet", () => {
    expect(reminderWords({ years: 2, changes: 0, older_than: "2024-12-16T00:00:00Z" } as AuditReminder)).toBe("Nothing is older than 16 December 2024 yet");
    expect(reminderWords({ years: 2, changes: 1204, older_than: "2024-12-16" } as AuditReminder)).toBe("1,204 changes are older than 16 December 2024");
  });
});

describe("General: folders and file names in plain words", () => {
  it("offers choices with an example and no pattern text; your own pattern opens its box", async () => {
    open("general");
    const day = await screen.findByRole("radio", { name: /^Year, month and day · a photo taken now: \d{4} \/ \d\d \/ \d\d$/ });
    await waitFor(() => expect(day).toBeChecked());
    expect(screen.queryByText(/\{/)).toBeNull();
    expect(screen.queryByLabelText("Folder pattern")).toBeNull();
    fireEvent.click(screen.getAllByRole("radio", { name: "Your own pattern…" })[0]);
    const box = await screen.findByLabelText("Folder pattern");
    fireEvent.change(box, { target: { value: "{YYYY}/{month_name}" } });
    fireEvent.blur(box);
    await waitFor(() => expect(archive.organization_template).toBe("{YYYY}/{month_name}"));
    expect(folderExample("{YYYY}/{MM}/{DD}", new Date(2026, 11, 19))).toBe("2026 / 12 / 19");
    expect(nameExample("{year}{month}{day}-{original_name}", new Date(2026, 11, 19))).toBe("20261219-IMG_4021.jpg");
  });

  it("a pattern of your own from before stays as it is and can be changed", async () => {
    archive = { ...archive, organization_template: "{YYYY}/{month_name}/{DD}" };
    open("general");
    expect(await screen.findByDisplayValue("{YYYY}/{month_name}/{DD}")).toBeInTheDocument();
    expect(engine.callsTo("settings/update_archive_settings")).toHaveLength(0);
  });
});

describe("Settings pages", () => {
  it("Features: one switch per feature with its words; a switch saves at once", async () => {
    open("features");
    const sw = await screen.findByRole("switch", { name: "Wait for my approval" });
    expect(screen.getByText(/New photos wait until you approve them/)).toBeInTheDocument();
    expect(screen.getByText(/Downloads a 100 MB depth model/)).toBeInTheDocument();
    // a turn is never written into a HEIC: said plainly where writing into files is switched on
    expect(screen.getByText(/A turned HEIC photo is the exception: its turn shows in this app and in exported copies, but other apps/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Coming later" })).toBeInTheDocument();
    fireEvent.click(sw);
    await waitFor(() => expect(engine.callsTo("settings/set_feature")).toEqual([{ feature: "review_before_archive", on: true }]));
    expect(await screen.findByRole("switch", { name: "Wait for my approval" })).toHaveAttribute("aria-checked", "true");
  });

  it("Map storage: the two map settings and the areas, in Settings", async () => {
    open("map");
    expect(await screen.findByText("The whole world, to town level")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("switch", { name: "Load detail online for other places" }));
    await waitFor(() => expect(engine.callsTo("settings/update_archive_settings")).toEqual([{ changes: { map_online_detail: false } }]));
  });

  it("General: choosing an archive folder layout saves it", async () => {
    open("general");
    fireEvent.click(await screen.findByRole("radio", { name: /^Year and month · / }));
    await waitFor(() => expect(engine.callsTo("settings/update_archive_settings")).toEqual([{ changes: { organization_template: "{YYYY}/{MM}" } }]));
  });

  it("Appearance: the accent colour and marks on photos", async () => {
    const set: boolean[] = [];
    open("appearance", { on: true, set: (on) => set.push(on) });
    fireEvent.click(screen.getByRole("radio", { name: "Green" }));
    expect(document.documentElement.dataset.accent).toBe("green");
    fireEvent.click(screen.getByRole("switch", { name: /Show marks on photos/ }));
    expect(set).toEqual([false]);
    expect(screen.getByText(/Your computer is set to/)).toBeInTheDocument();
  });

  it("Keys: Change… takes the next key press and saves it; the changed key then works as the standard one", async () => {
    open("keys");
    const row = (await screen.findByText("Red X on or off (delete later)")).closest("tr")!;
    fireEvent.click(within(row).getByRole("button", { name: "Change…" }));
    act(() => {
      window.dispatchEvent(new KeyboardEvent("keydown", { key: "z", bubbles: true }));
    });
    await waitFor(() => expect(engine.callsTo("settings/set_key_bindings")).toEqual([{ bindings: { red_x: "Z" } }]));
    // A key another action has is refused.
    fireEvent.click(within(row).getByRole("button", { name: "Change…" }));
    act(() => {
      window.dispatchEvent(new KeyboardEvent("keydown", { key: "f", bubbles: true }));
    });
    expect(await screen.findByText(/F is already the key for Favourite/)).toBeInTheDocument();

    const seen: string[] = [];
    const listen = (e: KeyboardEvent) => seen.push(e.key);
    window.addEventListener("keydown", listen);
    const pairs = aliases({ red_x: "Z" });
    const press = new KeyboardEvent("keydown", { key: "z", bubbles: true, cancelable: true });
    const onKey = (e: KeyboardEvent) => void passOn(e, pairs);
    window.addEventListener("keydown", onKey, true);
    document.body.dispatchEvent(press);
    window.removeEventListener("keydown", onKey, true);
    window.removeEventListener("keydown", listen);
    expect(seen).toEqual(["x"]); // passed on as the standard key, X
  });
});
