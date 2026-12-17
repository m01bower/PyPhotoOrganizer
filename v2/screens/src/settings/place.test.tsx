/** CC-026: the delete vault and prior revisions on Settings › Archive and disks, and the place chooser. */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import type { StorageRoot, TidyPreview } from "../api/types";
import { NoticeArea, NoticeProvider } from "../state/notices";
import { fakeEngine, type FakeEngine } from "../test/fakeEngine";
import { ArchiveDisks } from "./ArchiveDisks";

const page = <T,>(items: T[]) => ({ items, next_cursor: "", total: items.length });
let engine: FakeEngine;
let roots: StorageRoot[];

function root(root_id: number, name: string, extra: Partial<StorageRoot> = {}): StorageRoot {
  return {
    root_id, kind: "archive", name, position: 1, fill_limit_pct: 90, status: "active", volume_label: null, located_here: true,
    used_bytes: 0, free_bytes: 900 * 1024 ** 3, first_year: null, last_year: null, ...extra,
  };
}
const special = (root_id: number, kind: "delete_vault" | "prior_revision") =>
  root(root_id, kind === "delete_vault" ? "Delete vault" : "Prior revisions", { kind, position: null, fill_limit_pct: null });

function shown() {
  return render(
    <NoticeProvider>
      <ArchiveDisks />
      <NoticeArea />
    </NoticeProvider>,
  );
}

beforeEach(() => {
  engine = fakeEngine(3);
  roots = [];
  engine.on("storage/list_storage_roots", () => page(roots));
});
afterEach(() => engine.restore());

describe("Settings › Archive and disks: the delete vault and prior revisions", () => {
  it("the first archive disk says where deleted photos and prior revisions go, and lists them", async () => {
    engine.on("storage/create_storage_root", () => {
      roots = [root(1, "Photos A", { located_here: false })];
      return roots[0];
    });
    engine.on("storage/set_root_location", () => {
      roots = [root(1, "Photos A"), special(2, "prior_revision"), special(3, "delete_vault")];
      return roots[0];
    });
    shown();
    fireEvent.click(await screen.findByRole("button", { name: /Add an archive disk/ }));
    fireEvent.change(screen.getByLabelText("Disk name"), { target: { value: "Photos A" } });
    fireEvent.change(screen.getByLabelText("Folder on this computer"), { target: { value: "/media/disk/Photos/" } });
    fireEvent.click(screen.getByRole("button", { name: "Add the disk" }));
    expect(await screen.findByText(/Deleted photos go to “Photos - Delete vault” and prior revisions to “Photos - Prior revisions”/)).toBeInTheDocument();
    const table = await screen.findByRole("table", { name: "Disks" });
    await waitFor(() => expect(within(table).getAllByText("Delete vault")).toHaveLength(2));
    expect(within(table).getAllByText("Prior revisions")).toHaveLength(2);
  });

  it("a vault with its files straight in the chosen folder shows what tidying moves, then tidies it", async () => {
    roots = [root(1, "Photos A"), special(5, "delete_vault")];
    const plan: TidyPreview = { root_id: 5, needed: true, files: 12, missing: 0, place: "/media/disk/Stuff", folder: "/media/disk/Stuff/Delete vault" };
    engine.on("storage/preview_vault_own_folder", () => plan);
    engine.on("storage/set_vault_own_folder", () => plan);
    shown();
    fireEvent.click(await screen.findByRole("button", { name: "Delete vault" }));
    const box = await screen.findByRole("group", { name: "Tidy the delete vault" });
    expect(box).toHaveTextContent("12 files will move into /media/disk/Stuff/Delete vault. Nothing else in /media/disk/Stuff is touched.");
    expect(engine.callsTo("storage/set_vault_own_folder")).toHaveLength(0);           // a preview first
    fireEvent.click(within(box).getByRole("button", { name: "Tidy the delete vault into its own folder" }));
    await waitFor(() => expect(engine.callsTo("storage/set_vault_own_folder")).toEqual([{ root_id: 5 }]));
    expect(await screen.findByText("12 files moved into /media/disk/Stuff/Delete vault. Nothing else was touched.")).toBeInTheDocument();
  });

  it("a tidy vault offers no tidy; moving it shows the full folder before saving", async () => {
    roots = [root(1, "Photos A"), special(5, "delete_vault")];
    engine.on("storage/preview_vault_own_folder", () => ({ root_id: 5, needed: false, files: 0, missing: 0, place: "/a", folder: "/a" }));
    engine.on("storage/preview_root_place", (p) => `${p.location}/Delete vault`);
    engine.on("storage/set_root_place", () => ({ root: special(6, "delete_vault"), created: true, folder_name: null, untidy: false }));
    shown();
    fireEvent.click(await screen.findByRole("button", { name: "Delete vault" }));
    await waitFor(() => expect(engine.callsTo("storage/preview_vault_own_folder")).toHaveLength(1));
    expect(screen.queryByRole("group", { name: "Tidy the delete vault" })).toBeNull();
    fireEvent.change(screen.getByLabelText("Folder on this computer"), { target: { value: "/media/other" } });
    fireEvent.click(screen.getByRole("button", { name: "Choose another place…" }));
    const confirm = await screen.findByRole("group", { name: "Where it will go" });
    expect(confirm).toHaveTextContent("Deleted photos will go to /media/other/Delete vault");
    expect(engine.callsTo("storage/set_root_place")).toHaveLength(0);
    fireEvent.click(within(confirm).getByRole("button", { name: "Use this place" }));
    await waitFor(() => expect(engine.callsTo("storage/set_root_place")).toEqual([{ kind: "delete_vault", location: "/media/other" }]));
    expect(await screen.findByText("Delete vault is now /media/other/Delete vault.")).toBeInTheDocument();
  });
});
