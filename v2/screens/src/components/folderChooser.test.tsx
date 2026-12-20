import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { readdirSync, readFileSync, statSync } from "node:fs";
import { dirname, join, relative } from "node:path";
import { fileURLToPath } from "node:url";
import { afterEach, describe, expect, it, vi } from "vitest";
import { chooseFolder, confirmFolder, type Chosen } from "./FolderChooser";
import { parentFolder, systemFolderReason } from "./folderRules";

const SRC = join(dirname(fileURLToPath(import.meta.url)), "..");

function files(dir: string): string[] {
  return readdirSync(dir).flatMap((n) => {
    const p = join(dir, n);
    return statSync(p).isDirectory() ? files(p) : /\.(ts|tsx)$/.test(n) ? [p] : [];
  });
}

function desktop(pickFolder: ReturnType<typeof vi.fn>) {
  (window as unknown as { pyphotoDesktop?: unknown }).pyphotoDesktop = { pickFolder };
}

afterEach(() => {
  delete (window as unknown as { pyphotoDesktop?: unknown }).pyphotoDesktop;
});

const dialog = () => screen.findByRole("dialog", { name: "Is this the right folder?" });

describe("the one folder chooser (CC-078)", () => {
  it("is the only code that reaches the desktop folder picker", () => {
    const offenders = files(SRC)
      .filter((p) => !/\.test\.tsx?$/.test(p) && !p.endsWith(join("components", "FolderChooser.tsx")))
      .filter((p) => /desktopFolderPicker|pickFolder/.test(readFileSync(p, "utf8")))
      .map((p) => relative(SRC, p));
    expect(offenders).toEqual([]);
  });

  it("asks its question in the biggest text of the window", () => {
    const css = readFileSync(join(SRC, "components", "folderChooser.css"), "utf8");
    const size = (rule: RegExp) => Number(/font-size:\s*(\d+)px/.exec(rule.exec(css)?.[0] ?? "")?.[1]);
    const title = size(/\.fc-window \.modal-head strong[^}]*\}/);
    const others = [...css.matchAll(/font-size:\s*(\d+)px/g)].map((m) => Number(m[1])).filter((n) => n !== title);
    expect(title).toBeGreaterThan(Math.max(...others));
  });

  it("a GTK-style picker handing back the highlighted $Windows.~WS: refused in plain words, Up one level offers the disk", async () => {
    const pick = vi.fn().mockResolvedValueOnce("/media/me/Windows-SSD/$Windows.~WS");
    desktop(pick);
    let got: Chosen | null | undefined;
    void chooseFolder({ title: "Choose", lead: "Your backup will be in this folder:" }).then((c) => (got = c));
    const d = await dialog();
    expect(within(d).getByTestId("folder-confirm-path")).toHaveTextContent("/media/me/Windows-SSD/$Windows.~WS");
    expect(within(d).getByRole("alert")).toHaveTextContent(/"\$Windows\.~WS" is a hidden or system folder/);
    expect(within(d).queryByRole("button", { name: /Yes, use this folder/ })).toBeNull();
    fireEvent.click(within(d).getByRole("button", { name: /Up one level/ }));
    await waitFor(() => expect(within(d).getByTestId("folder-confirm-path")).toHaveTextContent(/^\/media\/me\/Windows-SSD$/));
    fireEvent.click(within(d).getByRole("button", { name: /Yes, use this folder/ }));
    await waitFor(() => expect(got).toEqual({ folder: "/media/me/Windows-SSD", final: "/media/me/Windows-SSD", makeFolder: false, warned: false }));
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("Choose again opens the picker again from the folder above; Cancel gives nothing", async () => {
    const pick = vi.fn().mockResolvedValueOnce("/home/me/Pictures/PhotoVault").mockResolvedValueOnce("/home/me/Pictures");
    desktop(pick);
    let got: Chosen | null | undefined;
    void chooseFolder({ title: "Choose", defaultPath: "/home/me/Pictures" }).then((c) => (got = c));
    fireEvent.click(within(await dialog()).getByRole("button", { name: /Choose again/ }));
    await waitFor(() => expect(pick).toHaveBeenCalledTimes(2));
    expect(pick.mock.calls[1][0]).toEqual({ title: "Choose", defaultPath: "/home/me/Pictures" });
    const d = await dialog();
    await waitFor(() => expect(within(d).getByTestId("folder-confirm-path")).toHaveTextContent(/^\/home\/me\/Pictures$/));
    fireEvent.click(within(d).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(got).toBeNull());
  });

  it("with a check, the exact final folder is shown, and a whole disk offers to make one folder", async () => {
    const check = vi.fn(async (f: string) => ({
      final: `${f}/PyPhotoOrganizer-Backup`,
      wholeDisk: { words: "You picked the whole disk. Backups need a folder of their own.", makeLabel: "Make the folder PyPhotoOrganizer-Backup here" },
    }));
    let got: Chosen | null | undefined;
    void confirmFolder("/media/me/Passport", { title: "t", check }).then((c) => (got = c));
    const d = await dialog();
    await waitFor(() => expect(within(d).getByTestId("folder-confirm-path")).toHaveTextContent("/media/me/Passport/PyPhotoOrganizer-Backup"));
    expect(within(d).getByText("You picked the whole disk. Backups need a folder of their own.")).toBeInTheDocument();
    expect(within(d).queryByRole("button", { name: /Yes, use this folder/ })).toBeNull();
    fireEvent.click(within(d).getByRole("button", { name: /Make the folder PyPhotoOrganizer-Backup here/ }));
    await waitFor(() => expect(got).toEqual({ folder: "/media/me/Passport", final: "/media/me/Passport/PyPhotoOrganizer-Backup", makeFolder: true, warned: false }));
  });

  it("nothing is returned before Yes", async () => {
    const onChosen = vi.fn();
    render(<span />);
    void confirmFolder("/home/me/Backup", { title: "t" }).then(onChosen);
    const d = await dialog();
    await act(async () => new Promise((r) => setTimeout(r, 50)));
    expect(onChosen).not.toHaveBeenCalled();
    fireEvent.click(within(d).getByRole("button", { name: /Yes, use this folder/ }));
    await waitFor(() => expect(onChosen).toHaveBeenCalledWith({ folder: "/home/me/Backup", final: "/home/me/Backup", makeFolder: false, warned: false }));
  });
});

describe("the system and hidden folder rule (the engine's rule too)", () => {
  it.each([
    "/media/me/Windows-SSD/$Windows.~WS", "/media/me/Windows-SSD/$Recycle.Bin", "/media/me/Passport/.Trash-1000",
    "/media/me/Windows-SSD/System Volume Information", "/media/me/Windows-SSD/Windows", "/media/me/Windows-SSD/Program Files (x86)",
    "/media/me/Windows-SSD/ProgramData", "/run/media/me/Windows-SSD/Recovery", "C:\\Windows", "C:\\Program Files\\x",
    "/", "/usr", "/etc/x", "/proc", "/sys", "/boot", "/var/lib", "/home", "/media",
  ])("refuses %s", (p) => expect(systemFolderReason(p)).toMatch(/system folder/));

  it.each(["/media/me/Windows-SSD", "/media/me/Windows-SSD/PyPhotoOrganizer-Backup", "/home/me/Pictures/Windows", "D:\\", "D:\\Photos", "/mnt/nas/Photos"])(
    "allows %s",
    (p) => expect(systemFolderReason(p)).toBeNull(),
  );

  it("knows the folder above", () => {
    expect(parentFolder("/media/me/Windows-SSD/$Windows.~WS")).toBe("/media/me/Windows-SSD");
    expect(parentFolder("/home")).toBe("/");
    expect(parentFolder("/")).toBeNull();
    expect(parentFolder("D:\\Photos")).toBe("D:\\");
    expect(parentFolder("D:\\")).toBeNull();
  });
});
