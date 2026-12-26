import { readFileSync } from "node:fs";
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { BackupEstimate, BackupProblem, BackupSettings, BackupSnapshot, BackupStatus, JobStatus } from "../api/types";
import { NoticeArea, NoticeProvider } from "../state/notices";
import { FakeError, fakeEngine, type FakeEngine } from "../test/fakeEngine";
import { BackupReminder, REMINDER_POLL_MS } from "./BackupReminder";
import { lineWords } from "./backupWords";
import { BackupWhereAtStart } from "./BackupWhere";
import { SettingsWindow } from "./SettingsWindow";
import { driveWords } from "./BackupPage";
import { yesThisFolder } from "../test/folderConfirm";

let engine: FakeEngine;
let status: BackupStatus;
let settings: BackupSettings;

function makeStatus(extra: Partial<BackupStatus> = {}): BackupStatus {
  return {
    state: "ok",
    folder: "/mnt/homeserver/backup",
    reachable: true,
    words: "Last backup: 17 December 2026, 09:12 · everything checked",
    last_good: "2026-12-17T09:12:00Z",
    last_good_snapshot: "s1",
    last_attempt: "2026-12-17T09:12:00Z",
    last_outcome: "checked",
    files: 40210,
    bytes: 612e9,
    first_backup_done: true,
    running_job_id: null,
    running_kind: null,
    last_full_check: "2026-12-01T03:00:00Z",
    full_check_due: false,
    line: "main",
    days_since_good: 0,
    remind: false,
    problems: [],
    problem_count: 0,
    refusal: null,
    warnings: [],
    folder_asked: true,
    ...extra,
  };
}

const estimate: BackupEstimate = {
  files_total: 40210,
  bytes_total: 612e9,
  files_to_copy: 40210,
  bytes_to_copy: 612e9,
  seconds: 19 * 3600,
  free_bytes: 2000e9,
  fits: true,
  words: "About 612 GB to copy (40,210 files), about 19 hours at background speed.",
};

function job(extra: Partial<JobStatus> = {}): JobStatus {
  return {
    job_id: 7,
    type: "backup_database",
    state: "running",
    progress_done: 1200,
    progress_total: 40210,
    message: "Copying photos",
    result: null,
    errors: [],
    created: "",
    started: "",
    finished: null,
    ...extra,
  };
}

beforeEach(() => {
  engine = fakeEngine(3);
  status = makeStatus();
  settings = {
    folder: status.folder,
    automatic: true,
    every_hours: 4,
    speed: "background",
    keep_all_days: 7,
    keep_daily_days: 30,
    keep_monthly_months: 12,
    deleted_grace_days: 30,
    full_check_days: 30,
    remind_after_days: 3,
  };
  engine.on("backup/get_backup_status", () => status);
  engine.on("backup/get_backup_settings", () => settings);
  engine.on("backup/set_backup_settings", (p) => (settings = { ...settings, ...(p.changes as Partial<BackupSettings>) }));
  engine.on("backup/preview_backup", () => estimate);
});
afterEach(() => {
  engine.restore();
  vi.useRealTimers();
});

function openBackup() {
  render(
    <NoticeProvider>
      <SettingsWindow page="backup" onPage={() => undefined} theme={{ choice: "dark", setChoice: () => undefined }} onClose={() => undefined} />
      <NoticeArea />
    </NoticeProvider>,
  );
}

const statusBox = () => screen.getByRole("region", { name: "How the backup stands" });

describe("Settings › Backup: how it stands", () => {
  it("says where the backup really goes: straight into the folder chosen (CC-078)", () => {
    const page = readFileSync("src/settings/BackupPage.tsx", "utf8");
    expect(page).toContain("The backup goes straight into the folder you choose.");
    expect(page).not.toContain("keeps its own folder");
  });

  it("all good: the engine's words, the ok look, the newest backup's size", async () => {
    openBackup();
    expect(await screen.findByText("Last backup: 17 December 2026, 09:12 · everything checked")).toBeInTheDocument();
    expect(statusBox()).toHaveAttribute("data-state", "ok");
    expect(statusBox()).toHaveClass("bk-ok");
    expect(within(statusBox()).getByText(/40,210 files, 612.0 GB/)).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "The first backup" })).toBeNull();
  });

  it("not set up: Back up now asks where the backup goes, then starts it (CC-077)", async () => {
    status = makeStatus({
      state: "not_set_up",
      folder: null,
      reachable: false,
      first_backup_done: false,
      folder_asked: false,
      words: "Your photos are not backed up yet. Choose where the backup goes under Settings › Backup.",
    });
    engine.on("backup/get_backup_suggestion", () => ({
      folder: "/media/me/Passport/PyPhotoOrganizer-Backup", other_disk: true, free_bytes: 9e11, words: "", why: "",
    }));
    engine.on("backup/check_backup_place", (p) => ({ folder: p.location, exists: false, same_disk: false, warning: null, problem: null, free_bytes: 9e11, backup_here: false, whole_disk: false }));
    engine.on("backup/set_backup_place", (p) => (status = makeStatus({ state: "never_run", folder: p.location as string, first_backup_done: false })));
    engine.on("backup/start_backup_now", () => 9);
    openBackup();
    expect(await screen.findByText("No folder chosen yet")).toBeInTheDocument();
    expect(statusBox()).toHaveAttribute("data-state", "not_set_up");
    expect(engine.callsTo("backup/preview_backup")).toEqual([]);
    fireEvent.click(within(statusBox()).getByRole("button", { name: /Back up now/ }));
    const ask = await screen.findByRole("dialog", { name: "Where should your backup go?" });
    expect(screen.queryByText(/Choose a backup folder first/)).toBeNull();
    fireEvent.click(await within(ask).findByRole("button", { name: "Use this place" }));
    await yesThisFolder();
    await waitFor(() => expect(engine.callsTo("backup/start_backup_now")).toHaveLength(1));
    expect(engine.callsTo("backup/set_backup_place")[0]).toEqual({ location: "/media/me/Passport/PyPhotoOrganizer-Backup", same_disk_ok: false, make_folder: false });
    expect(screen.queryByRole("dialog", { name: "Where should your backup go?" })).toBeNull();
  });

  it("never run: the first backup's estimate in words, size, time and free space; Back up now starts it", async () => {
    status = makeStatus({
      state: "never_run",
      first_backup_done: false,
      last_good: null,
      files: 0,
      bytes: 0,
      words: "No backup yet: the first backup runs in the background and can be interrupted.",
    });
    engine.on("backup/start_backup_now", () => 7);
    openBackup();
    const first = await screen.findByRole("region", {
      name: "The first backup",
    });
    expect(await within(first).findByText(estimate.words)).toBeInTheDocument();
    expect(within(first).getByText("about 19 hours at background speed")).toBeInTheDocument();
    expect(within(first).getByText("2.0 TB free in the backup folder")).toBeInTheDocument();
    fireEvent.click(within(first).getByRole("button", { name: "Start the first backup" }));
    await waitFor(() => expect(engine.callsTo("backup/start_backup_now")).toHaveLength(1));
    expect(await screen.findByText(/The first backup started/)).toBeInTheDocument();
  });

  it("a first backup that won't fit says so plainly", async () => {
    status = makeStatus({ state: "never_run", first_backup_done: false });
    engine.on("backup/preview_backup", () => ({
      ...estimate,
      fits: false,
      free_bytes: 100e9,
    }));
    openBackup();
    expect(await screen.findByText(/It won't fit: 612.0 GB must be copied and the backup folder has only 100.0 GB free/)).toBeInTheDocument();
  });

  it("running: the job's progress, asked again every two seconds until it ends", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    status = makeStatus({
      state: "running",
      running_job_id: 7,
      running_kind: "backup",
      words: "The first backup is running…",
    });
    let j = job();
    engine.on("jobs/get_job", () => j);
    openBackup();
    expect(await screen.findByText(/Copying photos · 3%/)).toBeInTheDocument();
    expect(statusBox()).toHaveClass("bk-busy");
    j = job({ progress_done: 20105 });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2100);
    });
    expect(await screen.findByText(/Copying photos · 50%/)).toBeInTheDocument();
    j = job({ state: "succeeded", progress_done: 40210 });
    status = makeStatus();
    await act(async () => {
      await vi.advanceTimersByTimeAsync(2100);
    });
    await waitFor(() => expect(statusBox()).toHaveAttribute("data-state", "ok"));
    const asked = engine.callsTo("jobs/get_job").length;
    await act(async () => {
      await vi.advanceTimersByTimeAsync(6000);
    });
    expect(engine.callsTo("jobs/get_job").length).toBe(asked);
  });

  it("running: Back up now again explains it is already running", async () => {
    status = makeStatus({
      state: "running",
      running_job_id: 7,
      running_kind: "backup",
    });
    engine.on("jobs/get_job", () => job());
    openBackup();
    fireEvent.click(await screen.findByRole("button", { name: /Back up now/ }));
    expect(await screen.findByText(/is running now; its progress is shown at the top/)).toBeInTheDocument();
  });

  it("unreachable: the look and the click explain what to do", async () => {
    status = makeStatus({
      state: "unreachable",
      reachable: false,
      words: "The backup folder cannot be reached now. Last backup: 17 December 2026, 09:12.",
    });
    openBackup();
    expect(await screen.findByText(/cannot be reached now\. Last backup/)).toBeInTheDocument();
    expect(statusBox()).toHaveClass("bk-warn");
    fireEvent.click(within(statusBox()).getByRole("button", { name: /Back up now/ }));
    expect(await screen.findByText(/Connect to your home network/)).toBeInTheDocument();
  });

  it("warnings show as small notes", async () => {
    status = makeStatus({
      warnings: ["Names that differ only by capitals are the same name in this folder."],
    });
    openBackup();
    expect(await screen.findByText("Names that differ only by capitals are the same name in this folder.")).toBeInTheDocument();
  });
});

describe("Settings › Backup: problems and refusals", () => {
  const damaged: BackupProblem = {
    kind: "damaged_here",
    words: "IMG_1234.jpg no longer matches its record on this computer",
    what_to_do: "Restore it from the backup, or check the disk",
    root_id: 2,
    relative_path: "2019/06/14/IMG_1234.jpg",
    can_restore_file: true,
    since: "2026-12-16T10:00:00Z",
  };
  const full: BackupProblem = {
    kind: "folder_full",
    words: "The backup folder is full",
    what_to_do: "Free some space on the server",
    root_id: null,
    relative_path: null,
    can_restore_file: false,
    since: null,
  };

  it("each problem with what to do; Restore this file brings the good copy back and tells where the damaged one is", async () => {
    status = makeStatus({
      state: "problem",
      problems: [damaged, full],
      problem_count: 2,
      words: "Last backup: 17 December 2026, 09:12 · 2 problems",
    });
    engine.on("backup/restore_file_from_backup", (p) => ({
      root_id: p.root_id,
      relative_path: p.relative_path,
      damaged_copy: "2019/06/14/IMG_1234 (damaged).jpg",
    }));
    openBackup();
    const list = await screen.findByRole("region", { name: "Problems" });
    expect(within(list).getByText("2 problems")).toBeInTheDocument();
    expect(within(list).getByText("Free some space on the server")).toBeInTheDocument();
    expect(
      within(list).getAllByRole("button", {
        name: /Restore this file from the backup/,
      }),
    ).toHaveLength(1);
    fireEvent.click(
      within(list).getByRole("button", {
        name: /Restore this file from the backup/,
      }),
    );
    await waitFor(() => expect(engine.callsTo("backup/restore_file_from_backup")).toEqual([{ root_id: 2, relative_path: "2019/06/14/IMG_1234.jpg" }]));
    expect(
      await screen.findByText(/IMG_1234.jpg was brought back from the backup and checked. The damaged file is kept beside it as IMG_1234 \(damaged\).jpg/),
    ).toBeInTheDocument();
  });

  it("refused: the words and what to do; a separate line only after a confirm saying nothing in the backup changes", async () => {
    status = makeStatus({
      state: "refused",
      words: "This database is older than the backup's newest snapshot.",
      refusal: {
        kind: "older_database",
        words: "This database is older than the backup's newest snapshot.",
        what_to_do: "Use the newest database, or start a separate line.",
        can_start_new_line: true,
      },
    });
    engine.on("backup/create_backup_line", () => (status = makeStatus({ line: "line-20261217-abc123" })));
    openBackup();
    const box = await screen.findByRole("region", {
      name: "Why backups are stopped",
    });
    expect(statusBox()).toHaveClass("bk-bad");
    expect(within(box).getByText("Use the newest database, or start a separate line.")).toBeInTheDocument();
    fireEvent.click(
      within(box).getByRole("button", {
        name: "Start a separate line of backups",
      }),
    );
    expect(engine.callsTo("backup/create_backup_line")).toEqual([]);
    expect(within(box).getByText(/Nothing in the backup folder is changed or removed/)).toBeInTheDocument();
    fireEvent.click(within(box).getByRole("button", { name: "Start a separate line" }));
    await waitFor(() => expect(engine.callsTo("backup/create_backup_line")).toHaveLength(1));
    await waitFor(() => expect(screen.queryByRole("region", { name: "Why backups are stopped" })).toBeNull());
  });

  it("a refusal a separate line cannot answer offers no such button", async () => {
    status = makeStatus({
      state: "refused",
      refusal: {
        kind: "other_computer",
        words: "Another computer is backing up here now.",
        what_to_do: "Wait until it has finished.",
        can_start_new_line: false,
      },
    });
    openBackup();
    const box = await screen.findByRole("region", {
      name: "Why backups are stopped",
    });
    expect(within(box).queryByRole("button")).toBeNull();
  });
});

describe("Settings › Backup: the folder (CC-078: confirmed, used as it is)", () => {
  const checked = (p: Record<string, unknown>) => ({
    folder: p.location as string, exists: true, same_disk: false, warning: null, problem: null, free_bytes: 1, backup_here: false, whole_disk: false,
  });
  const choose = async (path: string) => {
    fireEvent.change(await screen.findByLabelText("Backup folder on this computer"), { target: { value: path } });
    fireEvent.click(screen.getByRole("button", { name: /Choose/ }));
  };
  beforeEach(() => engine.on("backup/check_backup_place", checked));

  it("an empty Choose… says what to type", async () => {
    openBackup();
    fireEvent.click(await screen.findByRole("button", { name: /Choose another/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Type the full path of the folder first");
  });

  it("a good folder is confirmed, saved as it is and shown in large text", async () => {
    status = makeStatus({ state: "not_set_up", folder: null });
    engine.on("backup/set_backup_place", (p) => (status = makeStatus({ state: "never_run", folder: p.location as string, first_backup_done: false })));
    openBackup();
    await choose("/mnt/server/photos");
    expect(await screen.findByTestId("folder-confirm-path")).toHaveTextContent("/mnt/server/photos");
    expect(engine.callsTo("backup/set_backup_place")).toEqual([]);
    await yesThisFolder();
    await waitFor(() => expect(engine.callsTo("backup/set_backup_place")).toEqual([{ location: "/mnt/server/photos", same_disk_ok: false, make_folder: false }]));
    const shownFolder = await screen.findByText("/mnt/server/photos", { selector: ".bk-folder-big" });
    expect(shownFolder).toBeInTheDocument();
    expect(engine.callsTo("backup/set_backup_folder")).toEqual([]);
  });

  it("a hidden or system folder is refused before anything is asked", async () => {
    openBackup();
    await choose("/media/me/Windows-SSD/$Windows.~WS");
    expect(await screen.findByText(/hidden or system folder/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Yes, use this folder/ })).toBeNull();
    expect(engine.callsTo("backup/check_backup_place")).toEqual([]);
  });

  it.each([
    ["CONFLICT", "it holds another library's backup", { library_name: "Mum's photos" }, /already holds the backup of another library \("Mum's photos"\)/],
    ["EXTERNAL_FAILED", "cannot be written now", {}, /cannot be reached: cannot be written now\. If it is on your home server, connect/],
    [
      "PRECONDITION_FAILED",
      "a renamed file did not really move",
      { reason: "folder_unsafe" },
      /does not keep files safely: a renamed file did not really move/,
    ],
  ])("%s is explained in plain words", async (code, message, details, words) => {
    engine.on("backup/set_backup_place", () => {
      throw new FakeError(409, code, message, details);
    });
    openBackup();
    await choose("/mnt/server/other");
    await yesThisFolder();
    expect(await screen.findByRole("alert")).toHaveTextContent(words);
  });
});

describe("Settings › Backup: schedule, history and the whole-backup check", () => {
  it("the switch, hours, speed and history save at once", async () => {
    openBackup();
    fireEvent.click(
      await screen.findByRole("switch", {
        name: "Back up whenever the folder can be reached",
      }),
    );
    await waitFor(() =>
      expect(engine.callsTo("backup/set_backup_settings")).toContainEqual({
        changes: { automatic: false },
      }),
    );
    fireEvent.click(screen.getByRole("radio", { name: /Full/ }));
    await waitFor(() =>
      expect(engine.callsTo("backup/set_backup_settings")).toContainEqual({
        changes: { speed: "full" },
      }),
    );
    const grace = screen.getByLabelText("Deleted photos stay in the backup for how many days");
    fireEvent.change(grace, { target: { value: "90" } });
    fireEvent.blur(grace);
    await waitFor(() =>
      expect(engine.callsTo("backup/set_backup_settings")).toContainEqual({
        changes: { deleted_grace_days: 90 },
      }),
    );
    expect(await screen.findByText("Deleted photos stay in the backup for 90 days after the delete vault is emptied.")).toBeInTheDocument();
  });

  it("a number out of range is explained and not sent", async () => {
    openBackup();
    const hours = await screen.findByLabelText("At most every how many hours");
    fireEvent.change(hours, { target: { value: "500" } });
    fireEvent.blur(hours);
    expect(await screen.findByText("Hours between backups: type a whole number from 1 to 168.")).toBeInTheDocument();
    expect(engine.callsTo("backup/set_backup_settings")).toEqual([]);
  });

  it("the last check, due now, and Check the whole backup now", async () => {
    status = makeStatus({ full_check_due: true });
    engine.on("backup/start_backup_check", () => 9);
    openBackup();
    expect(await screen.findByText("Due now")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Check the whole backup now/ }));
    await waitFor(() => expect(engine.callsTo("backup/start_backup_check")).toHaveLength(1));
  });

  it("Check now before the first backup explains there is nothing to check", async () => {
    status = makeStatus({ state: "never_run", first_backup_done: false });
    openBackup();
    fireEvent.click(await screen.findByRole("button", { name: /Check the whole backup now/ }));
    expect(await screen.findByText(/nothing to check yet/)).toBeInTheDocument();
    expect(engine.callsTo("backup/start_backup_check")).toEqual([]);
  });
});

describe("Restore…", () => {
  const snaps: BackupSnapshot[] = [
    {
      snapshot_id: "s3",
      line: "main",
      generation: 3,
      made: "2026-12-17T09:12:00Z",
      files: 40210,
      bytes: 612e9,
      checked: true,
      full_check: false,
      latest: true,
      not_stored: 0,
    },
    {
      snapshot_id: "s2",
      line: "main",
      generation: 2,
      made: "2026-12-10T09:12:00Z",
      files: 40100,
      bytes: 610e9,
      checked: true,
      full_check: true,
      latest: false,
      not_stored: 2,
    },
  ];

  it("lists the backups with their badges, needs an empty folder, then shows the proof", async () => {
    engine.on("backup/list_backup_snapshots", () => ({
      items: snaps,
      next_cursor: "",
      total: 2,
    }));
    engine.on("backup/start_restore", () => 11);
    engine.on("jobs/get_job", () =>
      job({
        job_id: 11,
        type: "backup_restore",
        state: "succeeded",
        result: {
          folder: "/home/me/Restored",
          database: "/home/me/Restored/library.db",
          files_restored: 40210,
          files_failed: 0,
          renamed: [{ from: "2019/a:b.jpg", to: "2019/a_b.jpg" }],
          integrity: true,
          counts_match: true,
          hashes_match: true,
          photos: 40000,
          albums: 31,
          words: "Restored and checked: 40,210 files.",
        },
      }),
    );
    openBackup();
    fireEvent.click(await screen.findByRole("button", { name: /Restore…/ }));
    const dlg = await screen.findByRole("dialog", {
      name: "Restore from the backup",
    });
    expect(await within(dlg).findByText("Latest")).toBeInTheDocument();
    expect(within(dlg).getByText(/Whole check passed/)).toBeInTheDocument();
    expect(within(dlg).getByText("(2 not in it)")).toBeInTheDocument();
    expect(within(dlg).getAllByText("Main line")).toHaveLength(2);
    // the latest is picked; without a folder the click explains
    fireEvent.click(within(dlg).getByRole("button", { name: "Restore into this folder" }));
    expect(within(dlg).getByRole("alert")).toHaveTextContent(/Choose an empty folder/);
    fireEvent.click(within(dlg).getByRole("radio", { name: /10 December 2026/ }));
    fireEvent.change(within(dlg).getByLabelText("Empty folder to restore into"), { target: { value: "/home/me/Restored" } });
    fireEvent.click(within(dlg).getByRole("button", { name: "Restore into this folder" }));
    await waitFor(() => expect(engine.callsTo("backup/start_restore")).toEqual([{ snapshot_id: "s2", location: "/home/me/Restored" }]));
    const proof = await within(dlg).findByRole("region", {
      name: "Restore check",
    });
    expect(within(proof).getByText("Restored and checked: 40,210 files.")).toBeInTheDocument();
    expect(within(proof).getByText(/database opens and passes its integrity check/)).toBeInTheDocument();
    expect(within(proof).getByText(/40,000 photos, 31 albums/)).toBeInTheDocument();
    expect(within(proof).getByText("2019/a:b.jpg")).toBeInTheDocument();
  });

  it("a folder that is not empty is explained", async () => {
    engine.on("backup/list_backup_snapshots", () => ({
      items: snaps,
      next_cursor: "",
      total: 2,
    }));
    engine.on("backup/start_restore", () => {
      throw new FakeError(400, "INVALID_INPUT", "choose an empty folder: a restore never writes over anything");
    });
    openBackup();
    fireEvent.click(await screen.findByRole("button", { name: /Restore…/ }));
    const dlg = await screen.findByRole("dialog", {
      name: "Restore from the backup",
    });
    await within(dlg).findByText("Latest");
    fireEvent.change(within(dlg).getByLabelText("Empty folder to restore into"), { target: { value: "/home/me/Pictures" } });
    fireEvent.click(within(dlg).getByRole("button", { name: "Restore into this folder" }));
    expect(await within(dlg).findByRole("alert")).toHaveTextContent(
      "That folder cannot be used: choose an empty folder: a restore never writes over anything.",
    );
  });

  it("Restore… with no folder chosen explains instead of opening", async () => {
    status = makeStatus({
      state: "not_set_up",
      folder: null,
      reachable: false,
    });
    openBackup();
    fireEvent.click(await screen.findByRole("button", { name: /Restore…/ }));
    expect(await screen.findByText(/no backup to restore from yet/)).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "Restore from the backup" })).toBeNull();
  });

  it("a separate line's name is shown in words", () => {
    expect(lineWords("main")).toBe("Main line");
    expect(lineWords("line-20261217-abc123")).toBe("Separate line, started 17 December 2026");
  });
});

describe("the main window's backup reminder", () => {
  it("shows only when remind is true, and opens Settings › Backup", async () => {
    status = makeStatus({ state: "problem", remind: true, days_since_good: 5 });
    const sent: string[] = [];
    const spy = (e: Event) => sent.push((e as CustomEvent<string>).detail);
    window.addEventListener("pyphoto:menu", spy);
    render(<BackupReminder />);
    expect(await screen.findByText("Your last good backup is 5 days old.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Open Backup settings" }));
    window.removeEventListener("pyphoto:menu", spy);
    expect(sent).toEqual(["settings.backup"]);
    fireEvent.click(screen.getByRole("button", { name: "Hide the backup reminder" }));
    expect(screen.queryByRole("status", { name: "Backup reminder" })).toBeNull();
  });

  it("with no folder yet after Later: says so and asks where the backup goes; never when remind is false", async () => {
    status = makeStatus({ state: "not_set_up", folder: null, remind: false, folder_asked: false });
    const { unmount } = render(<BackupReminder />);
    await waitFor(() => expect(engine.callsTo("backup/get_backup_status")).toHaveLength(1));
    expect(screen.queryByRole("status", { name: "Backup reminder" })).toBeNull();
    unmount();
    status = makeStatus({ state: "not_set_up", folder: null, remind: true, folder_asked: true, days_since_good: null });
    engine.on("backup/get_backup_suggestion", () => ({ folder: null, other_disk: false, free_bytes: null, words: "No other disk is connected now.", why: "" }));
    render(<BackupReminder />);
    expect(await screen.findByText("Your photos are not backed up yet. Choose where the backup goes.")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Choose where the backup goes…" }));
    expect(await screen.findByRole("dialog", { name: "Where should your backup go?" })).toBeInTheDocument();
  });

  it("asks again every ten minutes", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    status = makeStatus({ remind: false });
    render(<BackupReminder />);
    await waitFor(() => expect(engine.callsTo("backup/get_backup_status")).toHaveLength(1));
    status = makeStatus({
      state: "unreachable",
      remind: true,
      days_since_good: 4,
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(REMINDER_POLL_MS + 100);
    });
    expect(await screen.findByText(/Your last good backup is 4 days old\. The backup folder cannot be reached/)).toBeInTheDocument();
  });
});

describe("asked once at start (CC-077)", () => {
  it("a set-up library with no backup folder is asked once; Later is remembered", async () => {
    status = makeStatus({ state: "not_set_up", folder: null, folder_asked: false, remind: false });
    engine.on("storage/list_storage_roots", () => ({ items: [{ root_id: 1 }], next_cursor: "" }));
    engine.on("backup/get_backup_suggestion", () => ({ folder: null, other_disk: false, free_bytes: null, words: "No other disk is connected now.", why: "" }));
    engine.on("backup/set_backup_later", () => (status = makeStatus({ state: "not_set_up", folder: null, folder_asked: true, remind: true })));
    const { unmount } = render(<BackupWhereAtStart />);
    const ask = await screen.findByRole("dialog", { name: "Where should your backup go?" });
    fireEvent.click(within(ask).getByRole("button", { name: "Later" }));
    await waitFor(() => expect(engine.callsTo("backup/set_backup_later")).toHaveLength(1));
    expect(screen.queryByRole("dialog", { name: "Where should your backup go?" })).toBeNull();
    unmount();
    render(<BackupWhereAtStart />);
    await waitFor(() => expect(engine.callsTo("backup/get_backup_status").length).toBeGreaterThan(1));
    expect(screen.queryByRole("dialog", { name: "Where should your backup go?" })).toBeNull();
  });

  it("not before Setup has made the folders", async () => {
    status = makeStatus({ state: "not_set_up", folder: null, folder_asked: false });
    engine.on("storage/list_storage_roots", () => ({ items: [], next_cursor: "" }));
    render(<BackupWhereAtStart />);
    await waitFor(() => expect(engine.callsTo("storage/list_storage_roots")).toHaveLength(1));
    expect(screen.queryByRole("dialog", { name: "Where should your backup go?" })).toBeNull();
  });
});

describe("a backup folder on a drive that is not open yet (CC-102)", () => {
  it("shows the engine's words naming the drive, without the last-backup line", () => {
    expect(driveWords({ state: "unreachable", words: "The drive 'Windows-SSD' is not open yet. Open it in Files, then click Back up now again. Last backup: yesterday." }))
      .toBe("The drive 'Windows-SSD' is not open yet. Open it in Files, then click Back up now again.");
    expect(driveWords({ state: "unreachable", words: "The backup folder cannot be reached now. No backup yet." })).toBeNull();
    expect(driveWords({ state: "ok", words: "The drive 'X' is not open yet." })).toBeNull();
  });
});
